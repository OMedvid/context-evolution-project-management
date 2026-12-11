"""Create a separate reproducible synthetic database; never overwrite it."""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from datetime import date, timedelta
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import app.db as db_module
import app.multidimensional as adaptive
from app.analytics import boundary
from app.db import get_db
from app.main import app
from app.models import (AdaptiveCoverage, AnalysisPeriod, Blockage, BlockageObservation, ContextVersion,
    Member, Participation, Project, ReviewCycle, ReviewDecision, Task, TaskEvent,
    WorkloadEntry, WorkRequest, WorkRequestEvent)

ROOT = Path(__file__).resolve().parent

def create_demo(path):
    path = Path(path).resolve()
    try: fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError: raise SystemExit(f'База {path} вже існує; її не змінено.')
    os.close(fd)
    url = f'sqlite:///{path.as_posix()}'
    old_url = db_module.DATABASE_URL
    db_module.DATABASE_URL = url
    try:
        cfg = Config(str(ROOT/'alembic.ini')); cfg.set_main_option('script_location',str(ROOT/'migrations')); command.upgrade(cfg,'head')
    finally: db_module.DATABASE_URL = old_url
    engine = create_engine(url, connect_args={'check_same_thread': False})
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    first = date(2025,1,6); begin = boundary(first)
    with sessions.begin() as db:
        project=Project(name='Демонстрація адаптивної моделі',description='Штучні записи.',stage='Демо',conditions='',created_at=begin-timedelta(days=2));db.add(project);db.flush()
        member=Member(name='Учасник демо');db.add(member);db.flush()
        part=Participation(project_id=project.id,member_id=member.id,role='performer',started_at=begin-timedelta(days=1));db.add(part);db.flush()
        c1=ContextVersion(project_id=project.id,version=1,stage='Початковий',conditions='',reason='Демо',effective_at=begin-timedelta(days=1),team_snapshot='[]');db.add(c1);db.flush()
        c2=ContextVersion(project_id=project.id,version=2,previous_id=c1.id,stage='Новий',conditions='',reason='Демо',effective_at=boundary(first+timedelta(days=35)),team_snapshot='[]');db.add(c2);db.flush()
        db.get(BlockageObservation,1).started_at=begin-timedelta(days=1)
        for k in ('Q','C'): db.get(AdaptiveCoverage,k).started_at=begin-timedelta(days=1)
        ids=[]
        for i in range(10):
            day=first+timedelta(days=7*i); start=boundary(day); ctx=c1 if i<5 else c2
            period=AnalysisPeriod(project_id=project.id,name=f'Період {i+1}',start_date=day,end_date=day+timedelta(days=6),closed_at=start+timedelta(days=7));db.add(period);db.flush();ids.append(period.id)
            tasklist=[]; number=5 if i==5 else 10
            for j in range(number):
                created=start+timedelta(hours=1); deadline=day+timedelta(days=3); good=(j < (number*8//10 if i<3 else number*5//10))
                completion=start+timedelta(days=2 if good else 5)
                t=Task(project_id=project.id,name=f'Демо {i+1}.{j+1}',initial_due_date=deadline,due_date=deadline,status='done',created_at=created,completed_at=completion);db.add(t);db.flush();tasklist.append(t)
                db.add_all([TaskEvent(task_id=t.id,field='status',old_value=None,new_value='todo',occurred_at=created,context_version_id=ctx.id),TaskEvent(task_id=t.id,field='status',old_value='todo',new_value='done',occurred_at=completion,context_version_id=ctx.id)])
                cycle=ReviewCycle(project_id=project.id,task_id=t.id,author='Демо',comment='',context_id=ctx.id,submitted_at=start+timedelta(hours=2),decided_at=start+timedelta(hours=3),idempotency_key=f's-{i}-{j}');db.add(cycle);db.flush()
                db.add(ReviewDecision(project_id=project.id,cycle_id=cycle.id,outcome='accepted' if good else 'returned',author='Демо',comment='',reason='',context_id=ctx.id,decided_at=start+timedelta(hours=3),idempotency_key=f'd-{i}-{j}'))
                if i != 4 or j < 2:
                    due=start+timedelta(days=2);r=WorkRequest(project_id=project.id,task_id=t.id,author_participation_id=part.id,recipient_participation_id=part.id,kind='help',subject=f'Запит {i+1}.{j+1}',body='',deadline=due,author='Демо',context_id=ctx.id,created_at=start+timedelta(hours=2),idempotency_key=f'r-{i}-{j}');db.add(r);db.flush()
                    db.add(WorkRequestEvent(project_id=project.id,request_id=r.id,kind='reply',body='',author='Демо',context_id=ctx.id,occurred_at=due+timedelta(hours=-1 if good else 1),idempotency_key=f'e-{i}-{j}'))
                if j < (1 if i<3 else 4):
                    db.add(Blockage(project_id=project.id,task_id=t.id,category='technical',explanation='Штучні дані',author='Демо',context_id=ctx.id,started_at=start+timedelta(hours=4),ended_at=start+timedelta(hours=5),end_author='Демо',end_comment='',end_context_id=ctx.id,end_system=0,idempotency_key=f'b-{i}-{j}'))
            db.add(WorkloadEntry(project_id=project.id,kind='capacity',participation_id=part.id,period_id=period.id,hours=40,author='Демо',context_id=ctx.id,created_at=start+timedelta(hours=1)))
            if i != 6:
                db.add(WorkloadEntry(project_id=project.id,kind='plan',task_id=tasklist[0].id,participation_id=part.id,period_id=period.id,hours=32 if i<3 else 48,author='Демо',context_id=ctx.id,created_at=start+timedelta(hours=2)))
        pid=project.id
    def override():
        with sessions() as db: yield db
    app.dependency_overrides[get_db]=override
    old_now=adaptive.now
    try:
        with TestClient(app) as client:
            base=f'/api/projects/{pid}/adaptive'; adaptive.now=lambda: boundary(first+timedelta(days=56))+timedelta(minutes=10)
            before=client.post(base+'/runs',json={'period_ids':ids[:8]});before.raise_for_status()
            candidate=next(r['candidate_record'] for r in before.json()['results'] if r['component']=='Q' and r['period']['id']==ids[7])
            adaptive.now=lambda: boundary(first+timedelta(days=56))+timedelta(hours=1)
            decision=client.post(base+'/decisions',json={'candidate_id':candidate['id'],'component':'Q','decision':'accept','author':'Демо','justification':'Штучне контрольне рішення','idempotency_key':'demo-q'});decision.raise_for_status()
            adaptive.now=lambda: boundary(first+timedelta(days=72))
            response=client.post(base+'/runs',json={'period_ids':ids});response.raise_for_status();run=response.json()
            rec_response=client.post(base+f"/runs/{run['id']}/recommendations");rec_response.raise_for_status()
            recommendations=rec_response.json()
            for component in ('T','L','Q','C','F'):
                match=next((r for r in recommendations if r['component']==component),None)
                if not match: raise RuntimeError(f'Немає контрольної рекомендації {component}')
                print('Рекомендація',component,match['evidence']['period']['name'],match['explanation'])
            print('База:',path,'; проєкт:',pid,'; запуск:',run['id'])
            for r in run['results']:
                if r['component'] in ('Q','L'):
                    print(r['period']['name'],r['component'],'x=',r['x'],'theta=',r['theta'],'B=',r['baseline'],'сигнал=',r['signal'],'рішення=',r['applied_decisions'],'причини=',r['reasons'])
    finally:
        adaptive.now=old_now;app.dependency_overrides.pop(get_db,None);engine.dispose()
    return path

if __name__ == '__main__': create_demo(ROOT/'adaptive-recommendations-demo.db')
