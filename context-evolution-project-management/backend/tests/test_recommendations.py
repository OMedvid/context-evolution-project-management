from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import demo_analytics
from app.db import get_db
from app.main import app
from app.models import Project, Task, AnalysisRun


def test_upgrade_preserves_analytics(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    import app.db
    url = f"sqlite:///{(tmp_path / 'migration.db').as_posix()}"
    monkeypatch.setattr(app.db, 'DATABASE_URL', url)
    cfg = Config('alembic.ini')
    command.upgrade(cfg, '0003')
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(text("INSERT INTO projects(id,name,description,stage,created_at,conditions) VALUES (1,'P','','A','2025-01-01','')"))
        db.execute(text("INSERT INTO analysis_periods(id,project_id,name,start_date,end_date,closed_at) VALUES (1,1,'P','2025-01-01','2025-01-01','2025-01-02')"))
        db.execute(text("INSERT INTO analysis_runs(id,project_id,input_hash,algorithm,parameters,input_snapshot,calculated_at) VALUES (1,1,'hash','v1','{}','{}','2025-01-02')"))
        db.execute(text('INSERT INTO analysis_results(id,run_id,period_id,result_json) VALUES (1,1,1,:value)'), {'value': '{"signal":true}'})
    command.upgrade(cfg, 'head')
    with engine.connect() as db:
        assert db.execute(text('SELECT input_hash FROM analysis_runs')).scalar_one() == 'hash'
        assert db.execute(text('SELECT result_json FROM analysis_results')).scalar_one() == '{"signal":true}'
        assert db.execute(text('SELECT count(*) FROM recommendations')).scalar_one() == 0
    engine.dispose()


def test_recommendations_decisions_and_outcomes(tmp_path, monkeypatch):
    monkeypatch.setattr(demo_analytics, 'DEMO', tmp_path / 'demo.db')
    demo_analytics.main()
    engine = create_engine(f"sqlite:///{(tmp_path / 'demo.db').as_posix()}", connect_args={'check_same_thread': False})
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as db:
        db.add(Project(name='Інший проєкт', description='', stage='Етап', conditions=''))
        db.commit()
        tasks_before = [(t.id, t.status, t.due_date) for t in db.scalars(select(Task).order_by(Task.id))]
    def override():
        with sessions() as db: yield db
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as c:
            base = '/api/projects/1'
            run = c.post(base+'/analysis/runs', json={}).json()
            result_ids = [r['id'] for r in run['results'] if r['signal']]
            assert len(result_ids) == 2
            url = f"{base}/analysis/runs/{run['id']}/recommendations"
            recommendations = c.get(url).json()
            assert [r['result_id'] for r in recommendations] == result_ids
            text = recommendations[0]['explanation']
            for fragment in ('10 із 20', '50%', '74%', '24 в. п.', '15 в. п.', '— 2 періоди'):
                assert fragment in text
            assert c.post(url).json() == recommendations
            rec = recommendations[0]; rec_url = f"{base}/recommendations/{rec['id']}"
            assert len(rec['evidence']['tasks']) == 10
            data = {'decision':'accepted', 'author':'Олена', 'comment':'Перевірити з командою', 'idempotency_key':'first'}
            accepted = c.post(rec_url+'/decisions', json=data).json()
            assert c.post(rec_url+'/decisions', json=data).json() == accepted
            assert c.post(rec_url+'/decisions', json={**data, 'comment':'Інший'}).status_code == 409
            assert c.post(rec_url+'/decisions', json={**data, 'comment':'   ', 'idempotency_key':'empty'}).status_code == 422
            out_url = rec_url+f"/decisions/{accepted['id']}/outcomes"
            outcome = {'status':'started', 'author':'Олена', 'description':'Почали обговорення', 'idempotency_key':'outcome'}
            assert len(c.post(out_url, json=outcome).json()['outcomes']) == 1
            assert len(c.post(out_url, json=outcome).json()['outcomes']) == 1
            rejected = c.post(rec_url+'/decisions', json={'decision':'rejected','author':'Олена','comment':'Відхилено після обговорення','idempotency_key':'second'}).json()
            assert rejected['id'] != accepted['id']
            assert c.post(out_url, json={**outcome, 'idempotency_key':'another'}).status_code == 409
            history = c.get(url).json()[0]['decisions']
            assert [d['decision'] for d in history] == ['accepted', 'rejected']
            assert history[0]['outcomes'][0]['decision_id'] == accepted['id']
            assert c.post('/api/projects/2/analysis/runs/%d/recommendations' % run['id']).status_code == 404
            assert c.post(f"/api/projects/2/recommendations/{rec['id']}/decisions", json=data).status_code == 404
            other = recommendations[1]
            assert c.post(f"{base}/recommendations/{other['id']}/decisions/{accepted['id']}/outcomes", json=outcome).status_code == 404
            newer = c.post(base+'/analysis/runs', json={'n_min':6}).json()
            assert newer['id'] != run['id']
            assert len(c.get(f"{base}/analysis/runs/{newer['id']}/recommendations").json()) == 2
            assert c.get(url).json()[0]['decisions'] == history
            assert c.get(base+f"/analysis/runs/{run['id']}").json() == run
        with sessions() as db:
            assert [(t.id, t.status, t.due_date) for t in db.scalars(select(Task).order_by(Task.id))] == tasks_before
            assert len(db.scalars(select(AnalysisRun)).all()) == 2
    finally:
        app.dependency_overrides.clear(); engine.dispose()
