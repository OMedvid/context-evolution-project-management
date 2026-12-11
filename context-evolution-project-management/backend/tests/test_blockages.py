from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app.db import Base,get_db
from app.main import app
from app.team_behavior_core import replay_blockage_snapshot, blockage_result_from_snapshot


def test_replay_intersections_context_and_unknown_history():
    t=datetime(2025,1,1,tzinfo=timezone.utc)
    def stamp(hours):return (t+timedelta(hours=hours)).isoformat()
    snap={'start':stamp(0),'cutoff':stamp(10),'contexts':[{'id':1,'version':1,'effective_at':stamp(1)},{'id':2,'version':2,'effective_at':stamp(5)}],
      'tasks':[{'id':1,'name':'A','created_at':stamp(-2),'events':[{'id':1,'occurred_at':stamp(-2),'old_value':None,'new_value':'todo'},{'id':2,'occurred_at':stamp(8),'old_value':'todo','new_value':'done'}]},
               {'id':2,'name':'B','created_at':stamp(-1),'events':[{'id':3,'occurred_at':stamp(-1),'old_value':None,'new_value':'todo'}]},
               {'id':3,'name':'missing','created_at':stamp(-1),'events':[]}],
      'blockages':[{'task_id':1,'category':'technical','started_at':stamp(-1),'ended_at':stamp(9)},
                   {'task_id':2,'category':'other','started_at':stamp(4),'ended_at':None}]}
    result=replay_blockage_snapshot(snap)
    assert (result['numerator'],result['denominator'],result['calendar_task_hours'])==(2,2,14)
    assert result['context_hours']=={'unknown':1.0,'1':5.0,'2':8.0}
    assert len(result['excluded_tasks'])==1
    assert result['categories']['technical']['calendar_task_hours']==8


def test_lifecycle_atomic_close_and_saved_run(tmp_path):
    engine=create_engine(f"sqlite:///{tmp_path / 'blocking.db'}",connect_args={'check_same_thread':False});Base.metadata.create_all(engine)
    sessions=sessionmaker(bind=engine,expire_on_commit=False)
    def override():
        with sessions() as db:yield db
    app.dependency_overrides[get_db]=override
    try:
      with TestClient(app) as c:
        p=c.post('/api/projects',json={'name':'P','stage':'S'}).json()['id'];q=c.post('/api/projects',json={'name':'Q','stage':'S'}).json()['id']
        t=c.post(f'/api/projects/{p}/tasks',json={'name':'T','initial_due_date':'2030-01-01','status':'todo'}).json()['id']
        now=datetime.now(timezone.utc);day=now.date().isoformat();period=c.post(f'/api/projects/{p}/periods',json={'name':'P','start_date':day,'end_date':day}).json()['id']
        base=f'/api/projects/{p}/blockages';body={'task_id':t,'category':'technical','explanation':'failure','author':'A','idempotency_key':'start'}
        assert c.post(f'/api/projects/{q}/blockages',json=body).status_code==404
        assert c.post(base,json={**body,'explanation':'  '}).status_code==422
        response=c.post(base,json=body);assert response.status_code==201
        bid=response.json()['id'];assert c.post(base,json=body).json()['id']==bid
        assert c.post(base,json={**body,'idempotency_key':'different'}).status_code==409
        run=c.post(f'{base}/analysis/runs/{period}').json();assert run['result']['numerator']==1
        assert c.patch(f'/api/tasks/{t}',json={'status':'done'}).status_code==200
        item=c.get(base).json()[0];assert item['ended_at'] and item['end_system'] and item['end_author']=='Система'
        assert c.post(base,json={**body,'idempotency_key':'done'}).status_code==409
        assert c.patch(f'/api/tasks/{t}',json={'status':'todo'}).json()['active_blockage_id'] is None
        assert next(x for x in c.get(f'{base}/analysis/runs').json() if x['id']==run['id'])==run
        assert blockage_result_from_snapshot(run['snapshot']) == run['result']
        nxt=c.post(base,json={**body,'idempotency_key':'next'}).json()['id'];end={'author':'A','comment':'ok','idempotency_key':'end'}
        assert c.post(f'{base}/{nxt}/end',json=end).status_code==201
        assert c.post(f'{base}/{nxt}/end',json=end).status_code==201
        assert c.post(f'{base}/{nxt}/end',json={**end,'idempotency_key':'again'}).status_code==409
    finally:app.dependency_overrides.clear();engine.dispose()


def test_migrate_0008_preserves_old_data(tmp_path,monkeypatch):
    from alembic import command
    from alembic.config import Config
    import app.db as db_module
    url=f"sqlite:///{tmp_path / 'old.db'}";monkeypatch.setattr(db_module,'DATABASE_URL',url)
    cfg=Config('alembic.ini');command.upgrade(cfg,'0008');engine=create_engine(url)
    with engine.begin() as db:
      db.execute(text("INSERT INTO projects (id,name,description,stage,conditions,created_at) VALUES (1,'P','','S','','2025-01-01')"))
      db.execute(text("INSERT INTO workload_entries (project_id,kind,hours,author,created_at) VALUES (1,'estimate',3,'A','2025-01-01')"))
      db.execute(text("INSERT INTO analysis_runs (project_id,input_hash,algorithm,parameters,input_snapshot,calculated_at) VALUES (1,'hash','old','{}','{}','2025-01-01')"))
      db.execute(text("INSERT INTO tasks (id,project_id,name,initial_due_date,due_date,status,created_at) VALUES (1,1,'T','2025-01-01','2025-01-01','todo','2025-01-01')"))
      db.execute(text("INSERT INTO review_cycles (project_id,task_id,author,comment,submitted_at,idempotency_key) VALUES (1,1,'A','','2025-01-01','review')"))
      db.execute(text("INSERT INTO members (id,name) VALUES (1,'A')"))
      db.execute(text("INSERT INTO participations (id,project_id,member_id,role,started_at) VALUES (1,1,1,'performer','2025-01-01')"))
      db.execute(text("INSERT INTO work_requests (project_id,author_participation_id,recipient_participation_id,kind,subject,body,deadline,author,created_at,idempotency_key) VALUES (1,1,1,'help','S','B','2025-01-02','A','2025-01-01','request')"))
    command.upgrade(cfg,'head')
    with engine.connect() as db:
      assert db.execute(text('SELECT hours FROM workload_entries')).scalar_one()==3
      assert db.execute(text('SELECT count(*) FROM analysis_runs')).scalar_one()==1
      assert db.execute(text('SELECT count(*) FROM review_cycles')).scalar_one()==1
      assert db.execute(text('SELECT count(*) FROM work_requests')).scalar_one()==1
      assert db.execute(text('SELECT count(*) FROM blockages')).scalar_one()==0
      assert db.execute(text('SELECT started_at FROM blockage_observation')).scalar_one()
    engine.dispose()
