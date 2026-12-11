"""Create a separate synthetic blockage demonstration without overwriting files."""
import os,sys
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
from app.models import Project,Task,TaskEvent,ContextVersion,AnalysisPeriod,Blockage
root=Path(__file__).resolve().parent;path=root/'blockages-demo.db'
try:fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
except FileExistsError:raise SystemExit('Демонстраційна база вже існує; її не змінено.')
os.close(fd);url=f'sqlite:///{path.as_posix()}';db_module.DATABASE_URL=url
cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));command.upgrade(cfg,'head')
engine=create_engine(url,connect_args={'check_same_thread':False});sessions=sessionmaker(bind=engine,expire_on_commit=False)
start=boundary(date(2025,1,6));end=boundary(date(2025,1,13))
with sessions.begin() as db:
 p=Project(name='Штучна демонстрація блокувань',description='Штучні приклади',stage='Демо',conditions='',created_at=start-timedelta(days=2));db.add(p);db.flush()
 c1=ContextVersion(project_id=p.id,version=1,stage='Демо',conditions='',reason='Початок',effective_at=start-timedelta(days=1),team_snapshot='[]');db.add(c1);db.flush()
 c2=ContextVersion(project_id=p.id,version=2,previous_id=c1.id,stage='Демо 2',conditions='',reason='Зміна',effective_at=start+timedelta(days=3),team_snapshot='[]');db.add(c2);db.flush()
 period=AnalysisPeriod(project_id=p.id,name='Період демо',start_date=date(2025,1,6),end_date=date(2025,1,12));empty=AnalysisPeriod(project_id=p.id,name='До створення завдань',start_date=date(2024,12,1),end_date=date(2024,12,7));db.add_all([period,empty]);db.flush()
 def make_task(name,status='todo'):
  task=Task(project_id=p.id,name=name,initial_due_date=date(2025,2,1),due_date=date(2025,2,1),status=status,created_at=start-timedelta(hours=4));db.add(task);db.flush()
  db.add(TaskEvent(task_id=task.id,field='status',old_value=None,new_value='todo',occurred_at=task.created_at,context_version_id=c1.id))
  return task
 a=make_task('Повторні блокування і зміна контексту');b=make_task('Одночасне активне блокування');done=make_task('Завершене завдання','done')
 finished=start+timedelta(days=4);db.add(TaskEvent(task_id=done.id,field='status',old_value='todo',new_value='done',occurred_at=finished,context_version_id=c2.id));done.completed_at=finished
 def block(task,cat,lo,hi,key,system=0):
  db.add(Blockage(project_id=p.id,task_id=task.id,category=cat,explanation='Штучна причина',author='Демо',context_id=c1.id,started_at=lo,idempotency_key=key,ended_at=hi,end_author=('Система' if system else 'Демо') if hi else None,end_comment=('Автоматичне зняття: завдання завершено' if system else 'Знято') if hi else None,end_context_id=c2.id if hi else None,end_system=system))
 block(a,'external',start-timedelta(hours=2),start+timedelta(days=4),'a1');block(a,'technical',start+timedelta(days=5),start+timedelta(days=6),'a2')
 block(b,'resources',start+timedelta(days=2),None,'b');block(done,'approval',start+timedelta(days=2),finished,'done',1)
 pid=p.id;period_id=period.id;empty_id=empty.id

def override():
 with sessions() as db:yield db
app.dependency_overrides[get_db]=override
try:
 with TestClient(app) as client:
  for i in (period_id,empty_id):
   response=client.post(f'/api/projects/{pid}/blockages/analysis/runs/{i}');response.raise_for_status()
finally:app.dependency_overrides.clear();engine.dispose()
print(f'Created {path}')
