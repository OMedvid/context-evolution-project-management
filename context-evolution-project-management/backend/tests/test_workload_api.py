from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db import Base, get_db
from app.main import app


def test_workload_api_history_isolation_and_snapshot(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'workload.db'}", connect_args={'check_same_thread': False})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    def override():
        with sessions() as db: yield db
    app.dependency_overrides[get_db] = override
    try:
        with TestClient(app) as c:
            p = c.post('/api/projects', json={'name':'P','stage':'S'}).json()['id']
            q = c.post('/api/projects', json={'name':'Q','stage':'S'}).json()['id']
            member = c.post('/api/members', json={'name':'A'}).json()['id']
            part = c.post(f'/api/projects/{p}/team', json={'member_id':member,'role':'performer'}).json()['id']
            task = c.post(f'/api/projects/{p}/tasks', json={'name':'T','initial_due_date':'2030-01-01','status':'todo'}).json()['id']
            today = datetime.now(ZoneInfo('Europe/Kyiv')).date()
            period = c.post(f'/api/projects/{p}/periods', json={'name':'P','start_date':str(today-timedelta(days=1)),'end_date':str(today+timedelta(days=1))}).json()['id']
            url = f'/api/projects/{p}/workload'
            cap = {'kind':'capacity','participation_id':part,'period_id':period,'hours':0,'author':'A'}
            assert c.post(url+'/entries', json={**cap, 'hours':-1}).status_code == 422
            assert c.post(f'/api/projects/{q}/workload/entries', json=cap).status_code == 404
            assert c.post(url+'/entries', json=cap).status_code == 201
            plan = {'kind':'plan','participation_id':part,'period_id':period,'task_id':task,'hours':4,'author':'A'}
            assert c.post(url+'/entries', json=plan).status_code == 201
            first = c.post(f'{url}/runs/{period}').json()
            assert first['result']['state'] == 'zero_capacity_with_work'
            assert first['result']['covered'] == 1
            assert c.post(url+'/entries', json={**cap, 'hours':8}).status_code == 201
            second = c.post(f'{url}/runs/{period}').json()
            assert second['result']['value'] == .5
            old = next(r for r in c.get(url+'/runs').json() if r['id'] == first['id'])
            assert old['result'] == first['result'] and old['snapshot'] == first['snapshot']
            assert len(c.get(url+'/entries').json()) == 3
    finally:
        app.dependency_overrides.clear(); engine.dispose()
