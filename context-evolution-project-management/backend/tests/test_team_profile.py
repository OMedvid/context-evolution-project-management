from datetime import datetime,timedelta,timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.db import Base,get_db
from app.main import app
from app.team_profile_core import replay_profile
from app.workload import prepare_workload
from app.quality import prepare_quality
from app.communications import prepare_communications
from app.blockages import prepare_blockages
from app.analytics import utc, boundary
from app.models import ContextVersion
from sqlalchemy import select


def test_profile_replay_and_components(tmp_path):
 engine=create_engine(f"sqlite:///{tmp_path / 'profile.db'}",connect_args={'check_same_thread':False});Base.metadata.create_all(engine);sessions=sessionmaker(bind=engine,expire_on_commit=False)
 def override():
  with sessions() as db:yield db
 app.dependency_overrides[get_db]=override
 try:
  with TestClient(app) as c:
   p=c.post('/api/projects',json={'name':'P','stage':'S'}).json()['id'];q=c.post('/api/projects',json={'name':'Q','stage':'S'}).json()['id']
   m=c.post('/api/members',json={'name':'A'}).json()['id'];member=c.post(f'/api/projects/{p}/team',json={'member_id':m,'role':'performer'}).json()['id']
   task=c.post(f'/api/projects/{p}/tasks',json={'name':'T','initial_due_date':'2030-01-01','status':'todo'}).json()['id']
   today=datetime.now(timezone.utc).date();period=c.post(f'/api/projects/{p}/periods',json={'name':'P','start_date':str(today),'end_date':str(today+timedelta(days=1))}).json()['id']
   work=f'/api/projects/{p}/workload/entries';c.post(work,json={'kind':'capacity','participation_id':member,'period_id':period,'hours':8,'author':'A'});c.post(work,json={'kind':'plan','task_id':task,'participation_id':member,'period_id':period,'hours':4,'author':'A'})
   with sessions.begin() as db:
    for context in db.scalars(select(ContextVersion).where(ContextVersion.project_id==p)): context.effective_at=boundary(today)-timedelta(hours=1)
   c.patch(f'/api/projects/{p}/context',json={'stage':'S2','conditions':'','reason':'test'})
   url=f'/api/projects/{p}/team-profile';run=c.post(f'{url}/runs/{period}').json()
   assert run['result']['T']['status']=='period_not_closed'
   assert run['result']['L']['value']==.5 and run['result']['Q']['value'] is None
   assert replay_profile(run['snapshot'])==run['result']
   assert run['snapshot']['context_status']=='mixed'
   calculated=datetime.fromisoformat(run['calculated_at'].replace('Z','+00:00'))
   with sessions() as db:
    for key,fn in [('L',prepare_workload),('Q',prepare_quality),('C',prepare_communications),('F',prepare_blockages)]:
     expected,_=fn(p,period,db,calculated)
     actual=run['result'][key].copy()
     if key=='C':actual.pop('open_queue')
     if key=='F':actual.pop('active_queue')
     assert expected==actual
   c.post(work,json={'kind':'capacity','participation_id':member,'period_id':period,'hours':16,'author':'A'})
   assert c.get(f'{url}/runs').json()[0]==run
   assert c.post(f'/api/projects/{q}/team-profile/runs/{period}').status_code==404
 finally:app.dependency_overrides.clear();engine.dispose()


def test_migrate_0009_preserves_existing_data(tmp_path,monkeypatch):
 from alembic import command
 from alembic.config import Config
 from sqlalchemy import text
 import app.db as db_module
 url=f"sqlite:///{tmp_path / 'old.db'}";monkeypatch.setattr(db_module,'DATABASE_URL',url)
 cfg=Config('alembic.ini');command.upgrade(cfg,'0009');engine=create_engine(url)
 with engine.begin() as db:
  db.execute(text("INSERT INTO projects (id,name,description,stage,conditions,created_at) VALUES (1,'P','','S','','2025-01-01')"))
  db.execute(text("INSERT INTO workload_entries (project_id,kind,hours,author,created_at) VALUES (1,'estimate',8,'A','2025-01-01')"))
  db.execute(text("INSERT INTO analysis_runs (project_id,input_hash,algorithm,parameters,input_snapshot,calculated_at) VALUES (1,'hash','old','{}','{}','2025-01-01')"))
 command.upgrade(cfg,'head')
 with engine.connect() as db:
  assert db.execute(text('SELECT hours FROM workload_entries')).scalar_one()==8
  assert db.execute(text('SELECT count(*) FROM analysis_runs')).scalar_one()==1
  assert db.execute(text('SELECT count(*) FROM team_profile_runs')).scalar_one()==0
 engine.dispose()
