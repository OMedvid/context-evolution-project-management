"""Create a separate synthetic request demonstration; never overwrite an existing database."""
import os, sys, json
from pathlib import Path
from datetime import date, timedelta
sys.path.insert(0,str(Path(__file__).resolve().parent))
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
import app.db as db_module
from app.db import get_db
from app.models import Project, Member, Participation, ContextVersion, AnalysisPeriod, WorkRequest, WorkRequestEvent
from app.analytics import boundary
from app.main import app

root=Path(__file__).resolve().parent;path=root/'communications-demo.db'
try: fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
except FileExistsError: raise SystemExit('Демонстраційна база вже існує; її не змінено.')
os.close(fd)
url=f'sqlite:///{path.as_posix()}';db_module.DATABASE_URL=url
cfg=Config(str(root/'alembic.ini'));cfg.set_main_option('script_location',str(root/'migrations'));command.upgrade(cfg,'head')
engine=create_engine(url,connect_args={'check_same_thread':False});sessions=sessionmaker(bind=engine,expire_on_commit=False)
start=boundary(date(2025,1,6));end=boundary(date(2025,1,13));due=start+timedelta(days=2,hours=12)
with sessions.begin() as db:
 p=Project(name='Штучна демонстрація робочих запитів',description='Штучні дані',stage='Демо',conditions='',created_at=start-timedelta(days=1));db.add(p);db.flush()
 a=Member(name='Автор демо');b=Member(name='Адресат демо');db.add_all([a,b]);db.flush()
 pa=Participation(project_id=p.id,member_id=a.id,role='leader',started_at=start-timedelta(days=1));pb=Participation(project_id=p.id,member_id=b.id,role='performer',started_at=start-timedelta(days=1));db.add_all([pa,pb]);db.flush()
 context=ContextVersion(project_id=p.id,version=1,stage='Демо',conditions='',reason='Штучна демонстрація',effective_at=start-timedelta(days=1),team_snapshot='[]');db.add(context);db.flush()
 period=AnalysisPeriod(project_id=p.id,name='Демо 6–12 січня 2025',start_date=date(2025,1,6),end_date=date(2025,1,12));db.add(period);db.flush()
 examples=[('Своєчасна відповідь','reply',due-timedelta(hours=1),due),('Запізніла відповідь','reply',due+timedelta(hours=2),due),('Без відповіді',None,None,due),('Строк ще не настав',None,None,end+timedelta(days=1000)),('Скасовано до строку','cancel',due-timedelta(seconds=1),due),('Скасовано на строк','cancel',due,due),('Скасовано після строку','cancel',due+timedelta(seconds=1),due),('Відповідь після періоду','reply',end+timedelta(hours=1),due)]
 for index,(title,kind,event_at,deadline) in enumerate(examples):
  r=WorkRequest(project_id=p.id,author_participation_id=pa.id,recipient_participation_id=pb.id,kind='help',subject=title,body='Штучний приклад',deadline=deadline,author='Демо',context_id=context.id,created_at=start+timedelta(hours=1),idempotency_key=f'r{index}');db.add(r);db.flush()
  if kind: db.add(WorkRequestEvent(project_id=p.id,request_id=r.id,kind=kind,body='Штучна подія',author='Демо',context_id=context.id,occurred_at=event_at,idempotency_key=f'e{index}'))
 pid=p.id;period_id=period.id

def override():
 with sessions() as db: yield db
app.dependency_overrides[get_db]=override
try:
 with TestClient(app) as client:
  response=client.post(f'/api/projects/{pid}/requests/analysis/runs/{period_id}');response.raise_for_status()
finally: app.dependency_overrides.clear();engine.dispose()
print(f'Created {path}')
