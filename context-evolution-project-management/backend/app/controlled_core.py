"""Pure controlled-baseline model; caller supplies ordered effective events."""
from dataclasses import dataclass
from datetime import date, timedelta
from math import isclose

from .analytics_core import Parameters


@dataclass(frozen=True)
class Evidence:
    period_id: int
    eligible: int
    on_time: int


@dataclass(frozen=True)
class ControlledState:
    theta: float | None = None
    baseline: float | None = None
    context_id: int | None = None
    agreement: str = 'initial'
    streak: int = 0
    last_end: date | None = None
    window: tuple[Evidence, ...] = ()


def update_controlled(state: ControlledState, *, start: date, end: date,
                      period_id: int, eligible: int, on_time: int,
                      context_status: str, context_id: int | None,
                      params: Parameters, decisions=()):
    if end < start or eligible < 0 or not 0 <= on_time <= eligible:
        raise ValueError('invalid observation')
    if context_status not in ('known', 'unknown', 'mixed') or (context_status == 'known' and context_id is None):
        raise ValueError('invalid context')
    gap = state.last_end is not None and start != state.last_end + timedelta(days=1)
    theta, baseline, context, agreement = state.theta, state.baseline, state.context_id, state.agreement
    streak, window = (0, ()) if gap else (state.streak, state.window)
    x = on_time / eligible if eligible else None
    deviation = None
    signal = False
    changed = context_status == 'known' and context is not None and context != context_id
    sufficient = context_status == 'known' and eligible >= params.n_min
    if sufficient and changed:
        theta, context, agreement, streak, window = x, context_id, 'unagreed', 0, ()
    applied = []
    # Events for an obsolete context are ignored; the caller orders them and
    # only supplies events effective by this period's start.
    for event in decisions:
        if sufficient and event['context_id'] == context == context_id:
            if event['decision'] == 'accept':
                baseline = event['candidate']['value']
                agreement, streak, window = 'agreed', 0, ()
            elif event['decision'] == 'keep':
                agreement, window = 'retained', ()
            else:
                raise ValueError('invalid decision')
            applied.append(event['id'])
    if context_status != 'known' or eligible < params.n_min:
        status = ('mixed_context' if context_status == 'mixed' else 'unknown_context') if context_status != 'known' else ('no_data' if not eligible else 'insufficient')
        streak, window = 0, ()
    else:
        if baseline is None:
            theta = baseline = x
            context, agreement, streak, window, status = context_id, 'agreed', 0, (), 'initialized'
        else:
            if changed:
                status = 'initialized'
            else:
                theta = (1 - params.alpha) * theta + params.alpha * x
                status = 'updated'
            deviation = baseline - x
            streak = streak + 1 if deviation > params.delta or isclose(deviation, params.delta, rel_tol=0, abs_tol=1e-12) else 0
            signal = streak >= params.k
        if agreement == 'unagreed':
            window = (window + (Evidence(period_id, eligible, on_time),))[-3:]
    candidate = None
    if agreement == 'unagreed' and len(window) == 3:
        numerator = sum(item.on_time for item in window)
        denominator = sum(item.eligible for item in window)
        candidate = {'context_id': context, 'periods': [item.__dict__ for item in window],
                     'numerator': numerator, 'denominator': denominator, 'value': numerator / denominator}
    new = ControlledState(theta, baseline, context, agreement, streak, end, window)
    return new, {'x': x, 'theta_previous': state.theta, 'theta': theta,
                 'baseline_previous': state.baseline, 'baseline': baseline,
                 'deviation': deviation, 'streak': streak, 'signal': signal,
                 'status': status, 'agreement': agreement, 'candidate': candidate,
                 'context_changed': changed, 'gap': gap, 'applied_decisions': applied}
