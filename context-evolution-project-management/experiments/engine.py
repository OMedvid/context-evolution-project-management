"""Reproducible aggregate-data experiment; never reads the application database."""
from dataclasses import dataclass
from datetime import date, timedelta
from math import isclose
from random import Random
from statistics import median
from app.analytics_core import Parameters, State, update

SCENARIOS = ('S1', 'S2', 'S3', 'S4', 'S5', 'S6', 'S7')
METHODS = ('static', 'ewma', 'context_ewma')
METHOD_NAMES = {'static': 'Статична база', 'ewma': 'EWMA без контексту', 'context_ewma': 'EWMA з контекстом'}
VERSION = 'aggregate-experiment-v1'


@dataclass(frozen=True)
class Observation:
    period: int
    n_eligible: int
    n_on_time: int
    context: int


def generate(scenario, seed):
    if scenario not in SCENARIOS: raise ValueError('Unknown scenario')
    rng = Random(f'{VERSION}:{scenario}:{seed}')
    result = []
    for t in range(1, 41):
        p, context, episode, n = .8, 1, None, 50
        if scenario in ('S2', 'S7') and t >= 16: p, episode = .5, [16, 40]
        if scenario == 'S3' and 16 <= t <= 18: p, episode = .5, [16, 18]
        if scenario == 'S4' and t >= 16: p, context = .6, 2
        if scenario == 'S5' and t >= 16:
            p, context = .7, 2
            if t >= 26: p, episode = .4, [26, 40]
        if scenario == 'S6' and t >= 16: p, context, episode = .5, 2, [16, 40]
        if scenario == 'S7' and 16 <= t <= 18: n = 3
        count = sum(rng.random() < p for _ in range(n))
        result.append({'period': t, 'n_eligible': n, 'n_on_time': count, 'x': count/n, 'context': context, 'p': p, 'problem': episode is not None, 'episode': episode})
    return result


def visible(dataset):
    """Remove all labels and probabilities before any method sees the input."""
    return [Observation(r['period'], r['n_eligible'], r['n_on_time'], r['context']) for r in dataset]


def calculate(observations, method, params):
    if method not in METHODS: raise ValueError('Unknown method')
    if len(observations) < 5 or any(o.n_eligible < params.n_min for o in observations[:5]): raise ValueError('Five sufficient calibration periods required')
    base = sum(o.n_on_time for o in observations[:5]) / sum(o.n_eligible for o in observations[:5])
    state = State(); streak = 0; last = None; output = []
    for o in observations:
        x = o.n_on_time/o.n_eligible if o.n_eligible else None
        start = date(2025, 1, 6) + timedelta(days=(o.period-1)*7); end = start + timedelta(days=6)
        if method == 'static':
            previous = base if o.period > 5 else None; theta = base if o.period >= 5 else None
            eligible = o.n_eligible >= params.n_min
            if last is not None and o.period != last + 1: streak = 0
            if o.period <= 5 or not eligible:
                streak = 0; signal = False; status = 'calibration' if o.period <= 5 else ('no_data' if not o.n_eligible else 'insufficient')
            else:
                d = base - x
                streak = streak + 1 if d > params.delta or isclose(d, params.delta, rel_tol=0, abs_tol=1e-12) else 0
                signal = streak >= params.k; status = 'updated'
            last = o.period
        else:
            state, r = update(state, start=start, end=end, eligible=o.n_eligible, on_time=o.n_on_time, context_status='known', context_id=o.context if method == 'context_ewma' else 1, params=params)
            # Initialization performs no comparison, even when an old context had a theta.
            previous, theta, signal, status, streak = (None if r['status'] == 'initialized' else r['theta_previous']), r['theta'], r['signal'], r['status'], r['streak']
        output.append({'period': o.period, 'x': x, 'previous': previous, 'theta': theta, 'signal': signal, 'status': status, 'streak': streak, 'sufficient': o.n_eligible >= params.n_min})
    return output


def ratio(n, d): return n/d if d else None


def counts_to_metrics(tp, fp, fn, tn):
    return {'tp':tp, 'fp':fp, 'fn':fn, 'tn':tn, 'precision':ratio(tp,tp+fp), 'recall':ratio(tp,tp+fn), 'f1':ratio(2*tp,2*tp+fp+fn), 'false_signal_rate':ratio(fp,fp+tn)}


def evaluate(dataset, results, eligible_only=False):
    tp=fp=fn=tn=0
    for truth, result in zip(dataset, results):
        if truth['period'] <= 5 or (eligible_only and not result['sufficient']): continue
        signal, problem = result['signal'], truth['problem']
        if signal and problem: tp += 1
        elif signal: fp += 1
        elif problem: fn += 1
        else: tn += 1
    metrics = counts_to_metrics(tp,fp,fn,tn)
    metrics['signal_periods'] = sum(r['signal'] for r in results if r['period'] > 5 and (not eligible_only or r['sufficient']))
    metrics['insufficient_periods'] = sum(not r['sufficient'] for r in results if r['period'] > 5)
    episodes = sorted({tuple(d['episode']) for d in dataset if d['episode']})
    metrics['episodes'] = [{'start': a, 'end': b, 'delay': next((r['period']-a for r in results if a <= r['period'] <= b and r['signal']), None)} for a,b in episodes]
    return metrics


def percentile(values, q):
    if not values: return None
    ordered = sorted(values); pos = (len(ordered)-1)*q; lower = int(pos); upper = min(lower+1, len(ordered)-1)
    return ordered[lower] + (ordered[upper]-ordered[lower])*(pos-lower)


def summarize(rows):
    totals = {k: sum(r[k] for r in rows) for k in ('tp','fp','fn','tn','signal_periods','insufficient_periods')}
    result = counts_to_metrics(totals['tp'],totals['fp'],totals['fn'],totals['tn']); result.update(totals)
    eps = [e for r in rows for e in r['episodes']]; delays = [e['delay'] for e in eps if e['delay'] is not None]
    result.update({'episode_count':len(eps), 'detected_count':len(delays), 'detected_rate':ratio(len(delays),len(eps)), 'missed_rate':ratio(len(eps)-len(delays),len(eps)), 'delay_count':len(delays), 'delay_median':median(delays) if delays else None, 'delay_q1':percentile(delays,.25), 'delay_q3':percentile(delays,.75)})
    return result
