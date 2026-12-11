from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db import Base, get_db
from app.main import app


def test_project_task_history_and_persistence(tmp_path):
    url = f"sqlite:///{tmp_path / 'test.db'}"
    engine = create_engine(url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    def override():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as client:
            p = client.post('/api/projects', json={'name': 'Проєкт', 'description': '', 'stage': 'Планування'})
            assert p.status_code == 201
            pid = p.json()['id']
            assert client.post('/api/projects', json={'name': '  ', 'stage': 'Етап'}).status_code == 422
            t = client.post(f'/api/projects/{pid}/tasks', json={'name': 'Завдання', 'initial_due_date': '2026-12-01', 'status': 'todo'})
            assert t.status_code == 201
            tid = t.json()['id']
            assert client.patch(f'/api/tasks/{tid}', json={'status': 'done'}).json()['completed_at']
            updated = client.patch(f'/api/tasks/{tid}', json={'due_date': '2026-12-05'}).json()
            assert updated['initial_due_date'] == '2026-12-01'
            assert updated['due_date'] == '2026-12-05'
            assert len(updated['events']) == 4
            assert client.patch(f'/api/tasks/{tid}', json={'status': 'in_progress'}).json()['completed_at'] is None
        engine.dispose()
        engine2 = create_engine(url, connect_args={'check_same_thread': False})
        sessions.configure(bind=engine2)
        with TestClient(app) as client:
            assert client.get('/api/projects').json()[0]['id'] == pid
            saved = client.get(f'/api/projects/{pid}/tasks').json()[0]
            assert saved['due_date'] == '2026-12-05'
            assert len(saved['events']) == 5
        engine2.dispose()
    finally:
        app.dependency_overrides.clear()


def test_team_context_assignments(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'team.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    def override():
        with sessions() as db: yield db
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as c:
            p = c.post('/api/projects', json={'name':'P', 'stage':'A'}).json()['id']
            q = c.post('/api/projects', json={'name':'Q', 'stage':'A'}).json()['id']
            m = c.post('/api/members', json={'name':'Ірина'}).json()['id']
            x = c.post(f'/api/projects/{p}/team', json={'member_id':m, 'role':'performer'}).json()['id']
            assert c.post(f'/api/projects/{p}/team', json={'member_id':m, 'role':'analyst'}).status_code == 409
            other = c.post(f'/api/projects/{q}/team', json={'member_id':m, 'role':'leader'}).json()['id']
            task = c.post(f'/api/projects/{p}/tasks', json={'name':'T','initial_due_date':'2026-12-01','status':'todo'}).json()
            tid = task['id']
            assert all(e['context_version'] == 2 for e in task['events'])
            assert c.patch(f'/api/tasks/{tid}', json={'participation_id':other}).status_code == 422
            assert c.patch(f'/api/tasks/{tid}', json={'participation_id':x}).json()['assignee']['name'] == 'Ірина'
            new = c.patch(f'/api/participations/{x}', json={'role':'analyst'}).json()['id']
            assert new != x
            t = c.get(f'/api/projects/{p}/tasks').json()[0]
            assert t['assignee']['participation_ended'] and t['assignments'][0]['role'] == 'performer'
            assert c.post(f'/api/participations/{new}/end').status_code == 200
            versions = c.get(f'/api/projects/{p}/contexts').json()
            assert [v['version'] for v in versions] == [4,3,2,1]
            assert versions[2]['team'][0]['role'] == 'performer'
            assert versions[1]['team'][0]['role'] == 'analyst'
            assert c.patch(f'/api/projects/{p}/context', json={'stage':'A','conditions':'','reason':''}).status_code == 200
            assert len(c.get(f'/api/projects/{p}/contexts').json()) == 4
            assert c.patch(f'/api/projects/{p}/context', json={'stage':'B','conditions':'C','reason':''}).status_code == 422
            assert c.patch(f'/api/projects/{p}/context', json={'stage':'B','conditions':'C','reason':'Зміна'}).status_code == 200
            t = c.patch(f'/api/tasks/{tid}', json={'status':'done', 'participation_id':None}).json()
            assert t['assignee'] is None and t['events'][-1]['context_version'] == 5
            assert len(c.get(f'/api/projects/{p}/contexts').json()) == 5
    finally:
        app.dependency_overrides.clear(); engine.dispose()


def test_migration_preserves_old_data(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    import app.db
    monkeypatch.setattr(app.db, 'DATABASE_URL', url)
    cfg = Config('alembic.ini')
    command.upgrade(cfg, '0001')
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(text("INSERT INTO projects VALUES (1, 'Old', '', 'Stage', '2026-01-01')"))
        db.execute(text("INSERT INTO tasks VALUES (1, 1, 'Task', '2026-01-01', '2026-01-01', 'todo', NULL, '2026-01-01')"))
        db.execute(text("INSERT INTO task_events VALUES (1, 1, 'status', NULL, 'todo', '2026-01-01')"))
    command.upgrade(cfg, 'head')
    with engine.connect() as db:
        assert db.execute(text('SELECT name FROM projects')).scalar_one() == 'Old'
        assert db.execute(text('SELECT name FROM tasks')).scalar_one() == 'Task'
        assert db.execute(text('SELECT context_version_id FROM task_events')).scalar_one() is None
        v = db.execute(text('SELECT version, stage, reason FROM context_versions')).one()
        assert v.version == 1 and v.stage == 'Stage' and 'оновлення системи' in v.reason
    engine.dispose()
