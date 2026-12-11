from datetime import date, timedelta

import pytest

from app.multidimensional_core import Parameters, State, update


def step(state, day, component='T', numerator=8, denominator=10, context=1,
         eligible=True, context_status='known', decisions=()):
    start = date(2020, 1, 1) + timedelta(days=day)
    return update(state, component=component, start=start, end=start, period_id=day + 1,
                  numerator=numerator, denominator=denominator, context_status=context_status,
                  context_id=context if context_status == 'known' else None,
                  eligible=eligible, reason=None if eligible else 'неповна історія',
                  params=Parameters(), decisions=decisions)


def test_directions_and_unclipped_load():
    for component, values in [('T', (8, 6)), ('Q', (8, 6)), ('C', (8, 6)),
                              ('F', (2, 4)), ('L', (8, 12))]:
        state, _ = step(State(), 0, component, values[0])
        state, first = step(state, 1, component, values[1])
        _, second = step(state, 2, component, values[1])
        assert first['deviation'] == pytest.approx(0.4 if component == 'L' else 0.2)
        assert not first['signal'] and second['signal']
        if component == 'L':
            assert first['x'] == pytest.approx(1.2)


def test_weighted_candidate_gap_and_context():
    state, _ = step(State(), 0)
    state, result = step(state, 1, numerator=4, denominator=5, context=2)
    assert result['context_changed'] and result['baseline'] == pytest.approx(.8)
    state, _ = step(state, 2, numerator=5, denominator=10, context=2)
    state, result = step(state, 3, numerator=15, denominator=20, context=2)
    assert result['candidate']['value'] == pytest.approx(24 / 35)
    state, result = step(state, 5, context=2)
    assert result['gap'] and result['candidate'] is None
    state, result = step(state, 6, context_status='mixed')
    assert result['status'] == 'ineligible' and state.window == ()


def test_invalid_observation_does_not_update_and_decision_is_component_specific():
    state, _ = step(State(), 0)
    state, invalid = step(state, 1, eligible=False)
    assert invalid['theta'] == invalid['baseline'] == pytest.approx(.8)
    assert invalid['reason'] == 'неповна історія'
    event = {'id': 1, 'component': 'Q', 'context_id': 1, 'decision': 'accept', 'candidate': {'value': .3}}
    state, result = step(state, 2, decisions=[event])
    assert result['baseline'] == pytest.approx(.8) and not result['applied_decisions']
    event['component'] = 'T'
    _, result = step(state, 3, decisions=[event])
    assert result['baseline'] == pytest.approx(.3) and result['applied_decisions'] == [1]


def test_parameters_and_observations_are_validated():
    with pytest.raises(ValueError): Parameters(delta=0)
    with pytest.raises(ValueError): step(State(), 0, numerator=11, denominator=10)
    with pytest.raises(ValueError): step(State(), 0, numerator=-1)
