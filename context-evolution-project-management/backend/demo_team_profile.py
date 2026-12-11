"""Create one synthetic multi-metric demo database; never overwrite an existing file."""
import os,sys,json
from pathlib import Path
from datetime import date,timedelta
sys.path.insert(0,str(Path(__file__).resolve().parent))
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import app.db as db_module
from app.db import get_db
from app.main import app
from app.analytics import boundary
from app.models import (Project,Member,Participation,ContextVersion,AnalysisPeriod,Task,TaskEvent,WorkloadEntry,
 ReviewCycle,ReviewDecision,WorkRequest,WorkRequestEvent,Blockage,BlockageObservation)
root=Path(__file__).resolve().parent;path=root/'team-profile-demo.db'
try:fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
except FileExistsError:raise SystemExit('Демонстраційна база вже існує; її не змінено.')
os.close(fd);url=f'sqlite:///{path.as_posix()}';db_module.DATABASE_URL=url
cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));command.upgrade(cfg,'head')
engine=create_engine(url,connect_args={'check_same_thread':False});sessions=sessionmaker(bind=engine,expire_on_commit=False)
start=boundary(date(2025,1,6));starts=[start,start+timedelta(days=7),start+timedelta(days=14)]
with sessions.begin() as db:
 p=Project(name='Штучна демонстрація профілю',description='Штучні дані; причинний зв’язок не встановлюється.',stage='Демо',conditions='',created_at=start-timedelta(days=2));db.add(p);db.flush()
 m=Member(name='Учасник демо');db.add(m);db.flush();part=Participation(project_id=p.id,member_id=m.id,role='performer',started_at=start-timedelta(days=1));db.add(part);db.flush()
 c1=ContextVersion(project_id=p.id,version=1,stage='Стабільний',conditions='',reason='Демо',effective_at=start-timedelta(days=1),team_snapshot='[]');db.add(c1);db.flush()
 c2=ContextVersion(project_id=p.id,version=2,previous_id=c1.id,stage='Зміна',conditions='',reason='Демо',effective_at=starts[1]+timedelta(days=3),team_snapshot='[]');db.add(c2);db.flush()
 db.get(BlockageObservation,1).started_at=start-timedelta(days=1)
 periods=[]
 for i in range(3):
  day=date(2025,1,6)+timedelta(days=7*i);per=AnalysisPeriod(project_id=p.id,name=['Стабільний','Напружений','Немає спостережень'][i],start_date=day,end_date=day+timedelta(days=6),closed_at=starts[i]+timedelta(days=8));db.add(per);db.flush();periods.append(per)
 for idx,per in enumerate(periods[:2]):
  begin=starts[idx];ctx=c1 if idx==0 else c2
  tasklist=[]
  for j in range(2):
   created=begin+timedelta(hours=1);completion=begin+timedelta(days=(2 if idx==0 or j==0 else 6));deadline=per.start_date+timedelta(days=3)
   t=Task(project_id=p.id,name=f'Демо {idx+1}.{j+1}',initial_due_date=deadline,due_date=deadline,status='done',created_at=created,completed_at=completion);db.add(t);db.flush();tasklist.append(t)
   db.add_all([TaskEvent(task_id=t.id,field='status',old_value=None,new_value='todo',occurred_at=created,context_version_id=c1.id),TaskEvent(task_id=t.id,field='status',old_value='todo',new_value='done',occurred_at=completion,context_version_id=ctx.id)])
   submission=begin+timedelta(days=1,hours=j);decision_at=submission+timedelta(hours=1)
   cycle=ReviewCycle(project_id=p.id,task_id=t.id,author='Демо',comment='Штучні дані',context_id=c1.id,submitted_at=submission,decided_at=decision_at,idempotency_key=f's-{idx}-{j}');db.add(cycle);db.flush()
   db.add(ReviewDecision(project_id=p.id,cycle_id=cycle.id,outcome='accepted' if idx==0 or j==0 else 'returned',author='Демо',comment='',reason='' if idx==0 or j==0 else 'Доопрацювання',context_id=ctx.id,decided_at=decision_at,idempotency_key=f'd-{idx}-{j}'))
   req_created=begin+timedelta(hours=2+j);due=begin+timedelta(days=2,hours=j);response=due-timedelta(hours=1) if idx==0 or j==0 else due+timedelta(hours=2)
   r=WorkRequest(project_id=p.id,task_id=t.id,author_participation_id=part.id,recipient_participation_id=part.id,kind='help',subject=f'Демо {idx}.{j}',body='Штучний запит',deadline=due,author='Демо',context_id=c1.id,created_at=req_created,idempotency_key=f'r-{idx}-{j}');db.add(r);db.flush()
   db.add(WorkRequestEvent(project_id=p.id,request_id=r.id,kind='reply',body='Відповідь',author='Демо',context_id=ctx.id,occurred_at=response,idempotency_key=f'e-{idx}-{j}'))
  db.add_all([WorkloadEntry(project_id=p.id,kind='capacity',participation_id=part.id,period_id=per.id,hours=40,author='Демо',context_id=c1.id,created_at=begin+timedelta(hours=1)),WorkloadEntry(project_id=p.id,kind='plan',task_id=tasklist[0].id,participation_id=part.id,period_id=per.id,hours=20 if idx==0 else 48,author='Демо',context_id=c1.id,created_at=begin+timedelta(hours=2))])
  if idx==1:
   blo=begin+timedelta(days=2);bhi=begin+timedelta(days=2,hours=2)
   db.add(Blockage(project_id=p.id,task_id=tasklist[1].id,category='technical',explanation='Штучна причина',author='Демо',context_id=c1.id,started_at=blo,ended_at=bhi,end_author='Демо',end_comment='Знято',end_context_id=c1.id,end_system=0,idempotency_key='block'))
 pid=p.id;period_ids=[x.id for x in periods]
def override():
 with sessions() as db:yield db
app.dependency_overrides[get_db]=override
try:
 with TestClient(app) as client:
  for i in period_ids:
   response=client.post(f'/api/projects/{pid}/team-profile/runs/{i}');response.raise_for_status()
   result=response.json()['result'];print(i,[(k,result[k]['value']) for k in ('T','L','Q','C','F')])
finally:app.dependency_overrides.clear();engine.dispose()
print(f'Created {path}')
