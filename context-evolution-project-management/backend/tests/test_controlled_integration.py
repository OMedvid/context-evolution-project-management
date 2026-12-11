from datetime import date, datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import demo_analytics
import app.analytics as analytics
from app.analytics import boundary, replay_controlled
from app.db import get_db
from app.main import app
from app.models import AnalysisPeriod, ContextVersion, Project, Task, TaskEvent


def test_upgrade_0004_preserves_saved_recommendations(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    import app.db
    url = f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    monkeypatch.setattr(app.db, 'DATABASE_URL', url)
    cfg = Config('alembic.ini')
    command.upgrade(cfg, '0004')
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(text("INSERT INTO projects(id,name,description,stage,created_at,conditions) VALUES (1,'P','','A','2025-01-01','')"))
        db.execute(text("INSERT INTO analysis_periods(id,project_id,name,start_date,end_date,closed_at) VALUES (1,1,'P','2025-01-01','2025-01-01','2025-01-02')"))
        db.execute(text("INSERT INTO analysis_runs(id,project_id,input_hash,algorithm,parameters,input_snapshot,calculated_at) VALUES (1,1,'old','timeliness-ewma-v1','{}','{}','2025-01-02')"))
        db.execute(text("INSERT INTO analysis_results(id,run_id,period_id,result_json) VALUES (1,1,1,'{}')"))
        db.execute(text("INSERT INTO recommendations(id,project_id,result_id,rule_code,rule_version,title,explanation,steps,evidence,created_at) VALUES (1,1,1,'rule','1','title','old explanation','[]','{}','2025-01-02')"))
    command.upgrade(cfg, 'head')
    with engine.connect() as db:
        assert db.execute(text('SELECT explanation FROM recommendations')).scalar_one() == 'old explanation'
        assert db.execute(text('SELECT result_json FROM analysis_results')).scalar_one() == '{}'
        assert db.execute(text('SELECT count(*) FROM baseline_candidates')).scalar_one() == 0
    engine.dispose()


def test_controlled_api_replay_and_historical_decisions(tmp_path, monkeypatch):
    monkeypatch.setattr(demo_analytics, 'DEMO', tmp_path / 'demo.db')
    demo_analytics.main()
    engine = create_engine(f"sqlite:///{(tmp_path / 'demo.db').as_posix()}", connect_args={'check_same_thread': False})
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    def override():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = override
    monkeypatch.setattr(analytics, 'now', lambda: datetime(2025, 3, 4, 12, tzinfo=timezone.utc))
    try:
        with TestClient(app) as client:
            base = '/api/projects/1'
            v1 = client.post(base+'/analysis/runs', json={}).json()
            run = client.post(base+'/analysis/runs', json={'method':'controlled_context_ewma_v2'}).json()
            assert run['algorithm'] == 'controlled_context_ewma_v2'
            rows = run['results']
            assert rows[5]['context_changed'] and rows[5]['baseline'] == .8
            assert rows[5]['deviation'] == .8-.75
            candidate = rows[7]['candidate']
            assert candidate['value'] == .75 and candidate['numerator'] == 45
            assert len(candidate['evidence']['result_ids']) == 3
            recs = client.get(base+f"/analysis/runs/{run['id']}/recommendations").json()
            assert recs and recs[0]['evidence']['baseline'] == .8
            assert 'Контрольна база B' in recs[0]['explanation']
            keep = {'candidate_id':candidate['id'], 'decision':'keep', 'author':'Олена', 'justification':'Поки зберегти', 'idempotency_key':'keep'}
            kept = client.post(base+'/baseline/decisions', json=keep).json()
            assert client.post(base+'/baseline/decisions', json=keep).json() == kept
            assert client.post(base+'/baseline/decisions', json={**keep, 'author':'Інша'}).status_code == 409
            accepted = client.post(base+'/baseline/decisions', json={**keep, 'decision':'accept', 'idempotency_key':'accept'}).json()
            with sessions() as db:
                other = Project(name='Other', description='', stage='A', conditions=''); db.add(other); db.commit(); other_id = other.id
            assert client.post(f'/api/projects/{other_id}/baseline/decisions', json={**keep, 'idempotency_key':'other'}).status_code == 404
            with sessions() as db:
                context = db.scalar(select(ContextVersion).where(ContextVersion.project_id == 1).order_by(ContextVersion.version.desc()))
                for start in (date(2025,3,3), date(2025,3,10)):
                    due = start + timedelta(days=3)
                    db.add(AnalysisPeriod(project_id=1, name=str(start), start_date=start, end_date=start+timedelta(days=6), closed_at=boundary(start+timedelta(days=7))))
                    for i in range(20):
                        created = boundary(start) + timedelta(hours=1)
                        task = Task(project_id=1, name='Test', initial_due_date=due, due_date=due, status='done' if i < 10 else 'todo', created_at=created)
                        task.events = [TaskEvent(field='status', old_value=None, new_value=task.status, occurred_at=created, context_version_id=context.id)]
                        db.add(task)
                db.commit()
            new = client.post(base+'/analysis/runs', json={'method':'controlled_context_ewma_v2'}).json()
            assert new['results'][8]['baseline'] == .8
            assert new['results'][9]['baseline'] == .75
            assert new['results'][9]['applied_decisions'] == [kept['id'], accepted['id']]
            assert client.get(base+f"/analysis/runs/{run['id']}").json() == run
            assert client.get(base+f"/analysis/runs/{v1['id']}").json() == v1
            assert client.post(base+'/analysis/runs', json={'method':'controlled_context_ewma_v2'}).json() == new
            replay = replay_controlled(new['input_snapshot'])
            for actual, reproduced in zip(new['results'], replay):
                for key in ('x', 'theta', 'baseline', 'deviation', 'streak', 'signal', 'agreement', 'applied_decisions'):
                    assert actual[key] == reproduced[key]
            keep_only = dict(new['input_snapshot'], baseline_decisions=[kept])
            assert replay_controlled(keep_only)[9]['baseline'] == .8
            with sessions() as db:
                first_evidence_period = date(2025, 2, 10)
                due = first_evidence_period + timedelta(days=3)
                created = boundary(first_evidence_period) + timedelta(hours=1)
                task = Task(project_id=1, name='Пізніше додане історичне завдання', initial_due_date=due, due_date=due, status='todo', created_at=created)
                task.events = [TaskEvent(field='status', old_value=None, new_value='todo', occurred_at=created, context_version_id=context.id)]
                db.add(task); db.commit()
            changed = client.post(base+'/analysis/runs', json={'method':'controlled_context_ewma_v2'}).json()
            assert changed['results'][9]['decision_evidence_changed']
            assert changed['results'][9]['baseline'] == .75
            assert client.get(base+f"/analysis/runs/{new['id']}").json() == new
            with sessions() as db:
                db.add(ContextVersion(project_id=1, version=3, previous_id=context.id, stage='New', conditions='', reason='New', team_snapshot='[]', effective_at=datetime(2025,3,4,10,tzinfo=timezone.utc)))
                db.commit()
            assert client.post(base+'/baseline/decisions', json={**keep, 'idempotency_key':'stale'}).status_code == 409
    finally:
        app.dependency_overrides.clear(); engine.dispose()
