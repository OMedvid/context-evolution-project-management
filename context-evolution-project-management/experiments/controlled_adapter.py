"""Adapter from visible aggregate observations to the application's v2 kernel."""
from datetime import date, timedelta

from app.controlled_core import ControlledState, update_controlled


def calculate_controlled(observations, params, unconditional=False):
    state = ControlledState()
    rows, events = [], []
    pending = None
    observed_context = None
    accepted_in_context = False
    for obs in observations:
        start = date(2025, 1, 6) + timedelta(days=(obs.period - 1) * 7)
        end = start + timedelta(days=6)
        if observed_context is not None and obs.context != observed_context:
            pending = None
            accepted_in_context = False
        observed_context = obs.context
        due = []
        if pending and obs.context == pending['context_id'] and obs.n_eligible >= params.n_min:
            pending['effective_period'] = obs.period
            pending['effective_at'] = start.isoformat()
            pending['baseline_before'] = state.baseline
            due = [pending]
        state, r = update_controlled(state, start=start, end=end, period_id=obs.period,
            eligible=obs.n_eligible, on_time=obs.n_on_time, context_status='known',
            context_id=obs.context, params=params, decisions=due)
        if due and due[0]['id'] in r['applied_decisions']:
            due[0]['baseline_after'] = state.baseline
            pending = None
            accepted_in_context = True
        rows.append({'period':obs.period, 'x':r['x'], 'previous':r['baseline_previous'],
                     'theta':r['theta'], 'baseline':r['baseline'], 'signal':r['signal'],
                     'status':r['status'], 'streak':r['streak'],
                     'sufficient':obs.n_eligible >= params.n_min,
                     'candidate':r['candidate'], 'applied_decisions':r['applied_decisions']})
        if unconditional and not accepted_in_context and pending is None and r['candidate']:
            pending = {'id':len(events)+1, 'synthetic':True, 'decision':'accept',
                       'context_id':obs.context, 'candidate':r['candidate'],
                       'formed_period':obs.period, 'formed_at_end':end.isoformat(),
                       'effective_period':None, 'effective_at':None,
                       'baseline_before':None, 'baseline_after':None}
            events.append(pending)
    return rows, events


def event_intervals(observations, rows, events):
    """Evaluate within the decision's context, from its start to its end."""
    for event in events:
        if event['effective_period'] is None:
            continue
        index = next(i for i, o in enumerate(observations) if o.period == event['formed_period'])
        first = index
        while first and observations[first-1].context == event['context_id']:
            first -= 1
        last = index + 1
        while last < len(observations) and observations[last].context == event['context_id']:
            last += 1
        relevant = [r for r in rows[first:last] if r['period'] > 5]
        before = [r for r in relevant if r['period'] < event['effective_period']]
        after = [r for r in relevant if r['period'] >= event['effective_period']]
        event.update({'before_periods':len(before), 'before_signals':sum(r['signal'] for r in before),
                      'after_periods':len(after), 'after_signals':sum(r['signal'] for r in after)})
