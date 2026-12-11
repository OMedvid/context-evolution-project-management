"""Independent component state transitions for the experimental model.

The caller supplies eligibility and effective decisions; this module does not
infer history coverage or persist decisions. Values are fractions, not percent.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from math import isclose, isfinite


METHOD = 'multidimensional_controlled_ewma_v1'
COMPONENTS = ('T', 'L', 'Q', 'C', 'F')


@dataclass(frozen=True)
class Parameters:
    alpha: float = 0.2
    delta: float = 0.15
    k: int = 2
    min_denominator: int = 5

    def __post_init__(self):
        if not isfinite(self.alpha) or not 0 < self.alpha <= 1:
            raise ValueError('alpha must be in (0, 1]')
        if not isfinite(self.delta) or self.delta <= 0:
            raise ValueError('delta must be positive')
        if any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in (self.k, self.min_denominator)):
            raise ValueError('k and min_denominator must be positive integers')


@dataclass(frozen=True)
class Evidence:
    period_id: int
    numerator: float
    denominator: float


@dataclass(frozen=True)
class State:
    theta: float | None = None
    baseline: float | None = None
    context_id: int | None = None
    agreement: str = 'initial'
    streak: int = 0
    last_end: date | None = None
    window: tuple[Evidence, ...] = ()


def update(state: State, *, component: str, start: date, end: date,
           period_id: int, numerator: float | None, denominator: float | None,
           context_status: str, context_id: int | None, eligible: bool,
           reason: str | None, params: Parameters, decisions=()):
    """Update one component. Decisions must already be ordered and effective.

    For L the caller establishes complete coverage and explicit work plans or
    zero-work confirmation. For every component it establishes history coverage.
    """
    if component not in COMPONENTS or end < start:
        raise ValueError('invalid component or period')
    if state.last_end is not None and start <= state.last_end:
        raise ValueError('periods must be ordered and non-overlapping')
    if context_status not in ('known', 'unknown', 'mixed') or (context_status == 'known' and context_id is None):
        raise ValueError('invalid context')
    for value in (numerator, denominator):
        if value is not None and (not isfinite(value) or value < 0):
            raise ValueError('invalid observation')
    if component != 'L' and numerator is not None and denominator is not None and numerator > denominator:
        raise ValueError('numerator exceeds denominator')
    x = numerator / denominator if numerator is not None and denominator else None
    sufficient = (eligible and context_status == 'known' and x is not None and
                  (component == 'L' or denominator >= params.min_denominator))
    gap = state.last_end is not None and start != state.last_end + timedelta(days=1)
    theta, baseline, context, agreement = state.theta, state.baseline, state.context_id, state.agreement
    streak, window = (0, ()) if gap else (state.streak, state.window)
    changed = sufficient and context is not None and context != context_id
    applied = []
    if not sufficient:
        streak, window = 0, ()
        status = 'ineligible'
    else:
        if changed:
            theta, context, agreement, streak, window = x, context_id, 'unagreed', 0, ()
        for event in decisions:
            if event['context_id'] != context_id or event['component'] != component:
                continue
            if event['decision'] == 'accept':
                value = event['candidate']['value']
                if not isfinite(value) or value < 0 or (component != 'L' and value > 1):
                    raise ValueError('invalid candidate')
                baseline, agreement, streak, window = value, 'agreed', 0, ()
            elif event['decision'] == 'keep':
                agreement, window = 'retained', ()
            else:
                raise ValueError('invalid decision')
            applied.append(event['id'])
        if baseline is None:
            theta = baseline = x
            context, agreement, streak, window, status = context_id, 'agreed', 0, (), 'initialized'
        else:
            if not changed:
                theta = (1 - params.alpha) * theta + params.alpha * x
            status = 'initialized' if changed else 'updated'
            deviation = x - baseline if component in ('L', 'F') else baseline - x
            streak = streak + 1 if deviation > params.delta or isclose(deviation, params.delta, rel_tol=0, abs_tol=1e-12) else 0
        if agreement == 'unagreed':
            window = (window + (Evidence(period_id, numerator, denominator),))[-3:]
    candidate = None
    if agreement == 'unagreed' and len(window) == 3:
        n, d = sum(e.numerator for e in window), sum(e.denominator for e in window)
        candidate = {'component': component, 'context_id': context, 'periods': [e.__dict__ for e in window],
                     'numerator': n, 'denominator': d, 'value': n / d}
    deviation = None if not sufficient or status == 'initialized' and state.baseline is None else (x - baseline if component in ('L', 'F') else baseline - x)
    new = State(theta, baseline, context, agreement, streak, end, window)
    return new, {'x': x, 'theta': theta, 'baseline_previous': state.baseline, 'baseline': baseline,
                 'deviation': deviation, 'streak': streak, 'signal': sufficient and streak >= params.k,
                 'status': status, 'reason': reason if not sufficient else None, 'gap': gap,
                 'agreement': agreement, 'context_changed': bool(changed), 'candidate': candidate,
                 'applied_decisions': applied}
