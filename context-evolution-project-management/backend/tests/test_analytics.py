from datetime import date, datetime, timedelta, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.analytics import boundary, make_snapshot
from app.analytics_core import Parameters, State, update
from app.db import Base, get_db
from app.main import app
from app.models import AnalysisPeriod, ContextVersion, Project, Task, TaskEvent


def step(state, x, i, context=1, status='known', n=20, params=Parameters()):
    start = date(2025, 1, 1) + timedelta(days=i)
    return update(state, start=start, end=start, eligible=n, on_time=round(x*n), context_status=status, context_id=context, params=params)


def test_reference_and_context_reset():
    state = State(); observed = []; signals = []
    for i, x in enumerate([.8,.8,.5,.5,.5,.75,.75,.75]):
        state, result = step(state, x, i, 1 if i < 5 else 2)
        observed.append(state.theta); signals.append(result['signal'])
    assert observed == pytest.approx([.8,.8,.74,.692,.6536,.75,.75,.75])
    assert signals == [False, False, False, True, True, False, False, False]


def test_parameters_and_breaks():
    for kwargs in [{'alpha':0}, {'alpha':1.1}, {'delta':-0.1}, {'delta':1.1}, {'k':0}, {'n_min':0}, {'alpha':float('nan')}]:
        with pytest.raises(ValueError): Parameters(**kwargs)
    Parameters(alpha=1, delta=0, k=1, n_min=1)
    state, _ = step(State(), .8, 0)
    state, r = step(state, .65, 1)
    assert r['streak'] == 1  # equality with delta
    state, r = step(state, .5, 3)
    assert r['gap'] and r['streak'] == 1 and not r['signal']
    state, r = step(state, .5, 4, status='mixed')
    assert r['status'] == 'mixed_context' and state.streak == 0
    old = state.theta
    state, r = step(state, 0, 5, n=0)
    assert r['status'] == 'no_data' and r['x'] is None and state.theta == old
    state, r = step(state, .5, 6, n=4)
    assert r['status'] == 'insufficient' and state.theta == old
    state, r = step(state, .5, 7, status='unknown', context=None)
    assert r['status'] == 'unknown_context' and state.streak == 0
    state, r = step(state, .5, 8, context=2)
    assert r['status'] == 'initialized' and state.theta == .5


def test_kyiv_dst_boundaries():
    assert boundary(date(2025,3,30)).isoformat() == '2025-03-29T22:00:00+00:00'
    assert boundary(date(2025,3,31)).isoformat() == '2025-03-30T21:00:00+00:00'
    assert boundary(date(2025,10,27)).isoformat() == '2025-10-26T22:00:00+00:00'


def test_history_snapshot_and_runs(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'analytic.db'}", connect_args={'check_same_thread':False})
    Base.metadata.create_all(engine); sessions = sessionmaker(bind=engine, expire_on_commit=False)
    day = date(2025,3,30); cutoff = boundary(day + timedelta(days=1))
    with sessions() as db:
        p = Project(name='P', description='', stage='A', conditions='', created_at=boundary(day-timedelta(days=2)))
        db.add(p); db.flush(); pid = p.id
        c = ContextVersion(project_id=pid, version=1, stage='A', conditions='', reason='initial', team_snapshot='[]', effective_at=boundary(day-timedelta(days=1)))
        db.add(c); db.flush()
        period = AnalysisPeriod(project_id=pid, name='Період', start_date=day, end_date=day, closed_at=cutoff+timedelta(hours=1)); db.add(period)
        def task(name, events, created=None, due=None):
            t = Task(project_id=pid, name=name, initial_due_date=day, due_date=due or day, status='todo', created_at=created or boundary(day))
            t.events = [TaskEvent(field='status', old_value=old, new_value=new, occurred_at=at) for old,new,at in events]
            db.add(t)
        base = boundary(day)
        task('reopen before', [(None,'done',base),('done','todo',cutoff-timedelta(microseconds=1))])
        task('reopen boundary', [(None,'done',base),('done','todo',cutoff)], due=day+timedelta(days=5))
        task('done at boundary', [(None,'todo',base),('todo','done',cutoff)])
        task('unknown history', [('todo','done',base)])
        task('late', [(None,'done',cutoff)], created=cutoff)
        db.commit()
    def override():
        with sessions() as db: yield db
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as client:
            assert client.post(f'/api/projects/{pid}/periods', json={'name':'overlap', 'start_date':str(day), 'end_date':str(day)}).status_code == 409
            result = client.post(f'/api/projects/{pid}/analysis/runs', json={}).json()
            row = result['results'][0]
            assert (row['n_eligible'], row['n_on_time'], row['n_excluded']) == (3,1,2)
            assert row['status'] == 'insufficient'
            assert {t['name']:t['on_time'] for t in row['tasks']}['reopen boundary'] is True
            assert client.post(f'/api/projects/{pid}/analysis/runs', json={}).json()['id'] == result['id']
            newer = client.post(f'/api/projects/{pid}/analysis/runs', json={'n_min':1}).json()
            assert newer['id'] != result['id'] and newer['results'][0]['theta'] == pytest.approx(1/3)
            assert client.get(f"/api/projects/{pid}/analysis/runs/{result['id']}").json() == result
            with sessions() as db:
                db.add(Task(project_id=pid, name='Пізно внесене', initial_due_date=day, due_date=day, status='todo', created_at=cutoff))
                db.commit()
            changed = client.post(f'/api/projects/{pid}/analysis/runs', json={}).json()
            assert changed['id'] != result['id'] and changed['results'][0]['n_excluded'] == 3
            assert client.get(f"/api/projects/{pid}/analysis/runs/{result['id']}").json() == result
            future = client.post(f'/api/projects/{pid}/periods', json={'name':'Future','start_date':'2999-01-01','end_date':'2999-01-01'}).json()
            assert client.post(f"/api/periods/{future['id']}/close").status_code == 422
        with sessions() as db:
            db.add(ContextVersion(project_id=pid, version=2, previous_id=c.id, stage='B', conditions='', reason='change', team_snapshot='[]', effective_at=base+timedelta(hours=2))); db.commit()
            assert make_snapshot(db, pid, Parameters())['observations'][0]['context_status'] == 'mixed'
    finally:
        app.dependency_overrides.clear(); engine.dispose()
