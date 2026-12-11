from datetime import datetime, timedelta, timezone
from app.team_behavior_core import workload, quality, communications, blockages

T = datetime(2025, 1, 1, tzinfo=timezone.utc)
H = timedelta(hours=1)


def test_workload_weighted_and_missing():
    result = workload([{'member_id': 1, 'planned_hours': 20, 'capacity_hours': 10}, {'member_id': 2, 'planned_hours': 10, 'capacity_hours': 30}])
    assert result['value'] == .75
    assert workload([{'member_id': 1, 'planned_hours': 5, 'capacity_hours': 0}])['state'] == 'zero_capacity_with_work'
    assert workload([{'member_id': 1, 'planned_hours': 5, 'capacity_hours': None}])['value'] is None


def test_first_decision_defines_period():
    result = quality([(1, T + 2*H, False), (1, T + 3*H, True), (2, T + 4*H, True)], T, T + 5*H)
    assert result == {'numerator': 1, 'denominator': 2, 'value': .5}
    assert quality([(1, T, True)], T + H, T + 2*H)['value'] is None


def test_communications_deadlines_and_cancellation():
    def row(deadline, response=None, cancellation=None):
        return {'created_at': T, 'deadline': deadline, 'responded_at': response, 'cancelled_at': cancellation}
    rows = [row(T+2*H, T+H), row(T+2*H, T+3*H), row(T+2*H), row(T+2*H, cancellation=T+H), row(T+5*H)]
    result = communications(rows, T, T+6*H, T+4*H)
    assert (result['numerator'], result['denominator'], result['unanswered'], result['median_response_hours']) == (1, 3, 1, 2)


def test_blockage_clips_and_counts_distinct_tasks():
    rows = [{'task_id': 1, 'start': T-H, 'end': T+H, 'category': 'technical'}, {'task_id': 1, 'start': T+2*H, 'end': None, 'category': 'other'}]
    result = blockages(rows, T, T+5*H, T+4*H, {1, 2})
    assert result['calendar_hours'] == 3
    assert result['blocked_tasks'] == 1
    assert result['value'] == .5
