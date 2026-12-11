from datetime import date, timedelta

import pytest

from app.analytics_core import Parameters
from app.controlled_core import ControlledState, update_controlled


def step(state, day, on_time, context=1, eligible=20, status='known'):
    start = date(2025, 1, 1) + timedelta(days=day)
    return update_controlled(state, start=start, end=start, period_id=day + 1,
                             eligible=eligible, on_time=on_time,
                             context_status=status, context_id=context,
                             params=Parameters())


def test_context_change_compares_with_unchanged_control_baseline():
    state, first = step(ControlledState(), 0, 16)
    assert first['baseline'] == first['theta'] == .8
    state, result = step(state, 1, 10, context=2)
    assert state.theta == .5 and state.baseline == .8
    assert result['streak'] == 1 and not result['signal']
    state, result = step(state, 2, 10, context=2)
    assert result['signal'] and state.baseline == .8
    state, result = step(state, 3, 10, context=2)
    assert result['candidate']['value'] == .5
    assert [p['period_id'] for p in result['candidate']['periods']] == [2, 3, 4]
    for i in range(4, 10):
        state, result = step(state, i, 10, context=2)
    assert state.baseline == .8
    assert state.theta == pytest.approx(.5)


def test_candidate_is_weighted_and_window_breaks_on_gap_or_bad_period():
    state, _ = step(ControlledState(), 0, 16)
    state, _ = step(state, 1, 5, 2, 10)
    state, _ = step(state, 2, 3, 2, 4)
    state, _ = step(state, 3, 10, 2, 20)
    state, _ = step(state, 5, 5, 2, 10)
    state, _ = step(state, 6, 15, 2, 20)
    state, result = step(state, 7, 6, 2, 10)
    assert result['candidate']['value'] == pytest.approx(26 / 40)
    state, result = step(state, 8, 0, None, 0, 'unknown')
    assert result['candidate'] is None and state.streak == 0
    assert state.baseline == .8


def test_ineligible_period_does_not_apply_a_decision_or_update_values():
    state, _ = step(ControlledState(), 0, 16)
    decision = {'id': 1, 'context_id': 1, 'decision': 'accept', 'candidate': {'value': .5}}
    new, result = update_controlled(state, start=date(2025, 1, 2), end=date(2025, 1, 2),
                                    period_id=2, eligible=4, on_time=2,
                                    context_status='known', context_id=1,
                                    params=Parameters(), decisions=[decision])
    assert new.theta == state.theta and new.baseline == state.baseline
    assert result['applied_decisions'] == []
