"""Pure sequential model. Values are fractions, never percentages."""
from dataclasses import dataclass
from datetime import date, timedelta
from math import isclose, isfinite


def timeliness_rate(eligible, on_time):
    """Fraction for a cohort, undefined when no task is eligible."""
    return on_time / eligible if eligible else None


@dataclass(frozen=True)
class Parameters:
    alpha: float = 0.2
    delta: float = 0.15
    k: int = 2
    n_min: int = 5

    def __post_init__(self):
        if not isfinite(self.alpha) or not 0 < self.alpha <= 1:
            raise ValueError('alpha must be in (0, 1]')
        if not isfinite(self.delta) or not 0 <= self.delta <= 1:
            raise ValueError('delta must be in [0, 1]')
        if isinstance(self.k, bool) or isinstance(self.n_min, bool) or not isinstance(self.k, int) or not isinstance(self.n_min, int) or self.k < 1 or self.n_min < 1:
            raise ValueError('k and n_min must be positive integers')


@dataclass(frozen=True)
class State:
    theta: float | None = None
    context_id: int | None = None
    streak: int = 0
    last_end: date | None = None


def update(state: State, *, start: date, end: date, eligible: int, on_time: int,
           context_status: str, context_id: int | None, params: Parameters):
    if end < start or eligible < 0 or not 0 <= on_time <= eligible:
        raise ValueError('invalid observation')
    if context_status not in ('known', 'unknown', 'mixed') or (context_status == 'known' and context_id is None):
        raise ValueError('invalid context')
    x = timeliness_rate(eligible, on_time)
    previous = state.theta
    streak = state.streak if state.last_end and start == state.last_end + timedelta(days=1) else 0
    deviation = None
    signal = False
    theta = previous
    context = state.context_id
    if context_status != 'known':
        status = 'mixed_context' if context_status == 'mixed' else 'unknown_context'
        streak = 0
    elif not eligible:
        status = 'no_data'; streak = 0
    elif eligible < params.n_min:
        status = 'insufficient'; streak = 0
    elif previous is None or context != context_id:
        status = 'initialized'; theta = x; context = context_id; streak = 0
    else:
        status = 'updated'
        deviation = previous - x
        streak = streak + 1 if deviation > params.delta or isclose(deviation, params.delta, rel_tol=0, abs_tol=1e-12) else 0
        signal = streak >= params.k
        theta = (1 - params.alpha) * previous + params.alpha * x
    return State(theta, context, streak, end), {
        'x': x, 'theta_previous': previous, 'theta': theta, 'deviation': deviation,
        'streak': streak, 'signal': signal, 'status': status,
        'context_changed': context_status == 'known' and state.context_id is not None and state.context_id != context_id,
        'gap': state.last_end is not None and start != state.last_end + timedelta(days=1),
    }
