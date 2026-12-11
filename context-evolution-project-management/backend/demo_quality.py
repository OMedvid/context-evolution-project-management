"""Create a separate, disposable quality demonstration database; never overwrite it."""
from pathlib import Path
import os
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import app.db as db_module
from app.db import get_db
from app.main import app

path = Path(__file__).resolve().parent / 'quality-demo.db'
if path.exists():
    raise SystemExit(f'База вже існує; її не перезаписано: {path}')
url = f'sqlite:///{path.as_posix()}'
db_module.DATABASE_URL = url
cfg = Config(str(Path(__file__).resolve().parent / 'alembic.ini'))
cfg.set_main_option('script_location', str(Path(__file__).resolve().parent / 'migrations'))
command.upgrade(cfg, 'head')
engine = create_engine(url, connect_args={'check_same_thread': False})
sessions = sessionmaker(bind=engine, expire_on_commit=False)
def override():
    with sessions() as db: yield db
app.dependency_overrides[get_db] = override

def post(c, path, data):
    r=c.post(path, json=data)
    r.raise_for_status()
    return r.json()

try:
  with TestClient(app) as c:
    p=post(c,'/api/projects',{'name':'Демонстрація перевірок','stage':'Дослідження'})['id']
    today=datetime.now(ZoneInfo('Europe/Kyiv')).date()
    period=post(c,f'/api/projects/{p}/periods',{'name':'Поточний демонстраційний період','start_date':str(today),'end_date':str(today+timedelta(days=6))})['id']
    base=f'/api/projects/{p}/quality'
    def task(name): return post(c,f'/api/projects/{p}/tasks',{'name':name,'initial_due_date':str(today+timedelta(days=7)),'status':'todo'})['id']
    def submit(t,key): return post(c,f'{base}/tasks/{t}/cycles',{'author':'Демо','comment':'Штучні дані','idempotency_key':key})['id']
    def decision(cycle,key,outcome,reason=''): return post(c,f'{base}/cycles/{cycle}/decision',{'author':'Демо','outcome':outcome,'reason':reason,'comment':'Штучний приклад','idempotency_key':key})
    a=task('Прийнято одразу'); b=task('Повернуто та прийнято повторно'); w=task('Очікує перевірки')
    decision(submit(a,'a'),'a1','accepted')
    decision(submit(b,'b'),'b1','returned','Потрібне уточнення')
    decision(submit(b,'b2'),'b3','accepted')
    submit(w,'w')
    post(c,f'{base}/runs/{period}',{})
finally:
  app.dependency_overrides.clear();engine.dispose()
print(f'Створено демонстраційну базу: {path}')
