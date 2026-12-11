from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from app.db import Base, get_db
from app.main import app
from app.models import ReviewCycle, ReviewDecision


def test_review_lifecycle_and_snapshots(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'quality.db'}", connect_args={'check_same_thread': False})
    Base.metadata.create_all(engine); sessions = sessionmaker(bind=engine, expire_on_commit=False)
    def override():
        with sessions() as db: yield db
    app.dependency_overrides[get_db] = override
    try:
      with TestClient(app) as c:
        p=c.post('/api/projects',json={'name':'P','stage':'S'}).json()['id']
        q=c.post('/api/projects',json={'name':'Q','stage':'S'}).json()['id']
        def task(name): return c.post(f'/api/projects/{p}/tasks',json={'name':name,'initial_due_date':'2030-01-01','status':'todo'}).json()['id']
        a,b,waiting,old=map(task,['A','B','Очікує','Старе'])
        today=datetime.now(ZoneInfo('Europe/Kyiv')).date()
        period=c.post(f'/api/projects/{p}/periods',json={'name':'P','start_date':str(today),'end_date':str(today)}).json()['id']
        base=f'/api/projects/{p}/quality'
        def submit(t,key): return c.post(f'{base}/tasks/{t}/cycles',json={'author':'A','comment':'результат','idempotency_key':key})
        def decide(cycle,key,outcome,reason=''): return c.post(f'{base}/cycles/{cycle}/decision',json={'author':'B','comment':'','reason':reason,'outcome':outcome,'idempotency_key':key})
        assert c.post(f'{base}/cycles/9999/decision',json={'author':'B','outcome':'accepted','idempotency_key':'x'}).status_code == 404
        ca=submit(a,'a').json()['id']; assert submit(a,'a').json()['id']==ca
        assert submit(a,'other').status_code==409
        da=decide(ca,'da','accepted'); assert da.status_code==201 and decide(ca,'da','accepted').json()==da.json()
        assert decide(ca,'different','accepted').status_code==409
        cb=submit(b,'b').json()['id']; assert decide(cb,'db','returned').status_code==422
        assert decide(cb,'db','returned','Причина').status_code==201
        cb2=submit(b,'b2').json()['id']; assert decide(cb2,'db2','accepted').status_code==201
        submit(waiting,'wait')
        co=submit(old,'old').json()['id']; decide(co,'old-d','returned','Причина')
        with sessions.begin() as db:
            cycle=db.get(ReviewCycle,co); d=db.scalar(select(ReviewDecision).where(ReviewDecision.cycle_id==co))
            past=datetime.now(timezone.utc)-timedelta(days=3); cycle.submitted_at=past-timedelta(minutes=1); cycle.decided_at=past; d.decided_at=past
        co2=submit(old,'old2').json()['id']; decide(co2,'old-d2','accepted')
        assert c.get(f'/api/projects/{q}/quality/tasks/{a}/cycles').status_code==404
        assert c.post(f'/api/projects/{q}/quality/cycles/{ca}/decision',json={'author':'B','outcome':'accepted','idempotency_key':'z'}).status_code==404
        run=c.post(f'{base}/runs/{period}').json()
        assert (run['result']['numerator'],run['result']['denominator'])==(1,2)
        assert [x['task_id'] for x in run['result']['pending']]==[waiting]
        emptyperiod=c.post(f'/api/projects/{p}/periods',json={'name':'Empty','start_date':str(today+timedelta(days=2)),'end_date':str(today+timedelta(days=2))}).json()['id']
        empty=c.post(f'{base}/runs/{emptyperiod}').json(); assert empty['result']['value'] is None
        cw=c.get(f'{base}/tasks/{waiting}/cycles').json()[0]['id']; decide(cw,'wait-d','accepted')
        # A later decision must not leak into a closed period: the cycle was still pending at its boundary.
        from app.analytics import boundary
        yesterday=today-timedelta(days=1)
        historic=c.post(f'/api/projects/{p}/periods',json={'name':'??????','start_date':str(yesterday),'end_date':str(yesterday)}).json()['id']
        with sessions.begin() as db:
            db.get(ReviewCycle,cw).submitted_at=boundary(yesterday)+timedelta(hours=1)
        historic_run=c.post(f'{base}/runs/{historic}').json()['result']
        assert historic_run['value'] is None
        assert waiting in [item['task_id'] for item in historic_run['pending']]
        stored=next(x for x in c.get(f'{base}/runs').json() if x['id']==run['id'])
        assert stored==run
        assert c.get(f'/api/projects/{p}/tasks').json()[0]['status']=='todo'
    finally:
      app.dependency_overrides.clear();engine.dispose()


def test_explicit_no_plan_resets_previous_plans(tmp_path):
    engine=create_engine(f"sqlite:///{tmp_path / 'zero.db'}",connect_args={'check_same_thread':False}); Base.metadata.create_all(engine)
    sessions=sessionmaker(bind=engine,expire_on_commit=False)
    def override():
      with sessions() as db: yield db
    app.dependency_overrides[get_db]=override
    try:
      with TestClient(app) as c:
        p=c.post('/api/projects',json={'name':'P','stage':'S'}).json()['id']; m=c.post('/api/members',json={'name':'M'}).json()['id']
        part=c.post(f'/api/projects/{p}/team',json={'member_id':m,'role':'performer'}).json()['id']
        tid=c.post(f'/api/projects/{p}/tasks',json={'name':'T','initial_due_date':'2030-01-01','status':'todo'}).json()['id']
        today=datetime.now(ZoneInfo('Europe/Kyiv')).date(); period=c.post(f'/api/projects/{p}/periods',json={'name':'P','start_date':str(today),'end_date':str(today)}).json()['id']
        url=f'/api/projects/{p}/workload'; common={'participation_id':part,'period_id':period,'author':'A'}
        def put(**kw): return c.post(url+'/entries',json={**common,**kw})
        def value(): return c.post(f'{url}/runs/{period}').json()['result']['planned_hours']
        put(kind='capacity',hours=8); assert value() is None
        put(kind='no_plan',hours=0); assert value()==0
        put(kind='plan',task_id=tid,hours=3); assert value()==3
        put(kind='no_plan',hours=0); assert value()==0
        assert put(kind='no_plan',hours=1).status_code==422
    finally:
      app.dependency_overrides.clear();engine.dispose()


def test_upgrade_from_0006_preserves_workload(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    import app.db as db_module
    url=f"sqlite:///{tmp_path / 'upgrade.db'}"
    monkeypatch.setattr(db_module, 'DATABASE_URL', url)
    cfg=Config('alembic.ini'); command.upgrade(cfg,'0006')
    engine=create_engine(url)
    with engine.begin() as db:
      db.execute(text("INSERT INTO projects (id,name,description,stage,conditions,created_at) VALUES (1,'Старий','','S','','2025-01-01')"))
      db.execute(text("INSERT INTO workload_entries (project_id,kind,hours,author,created_at) VALUES (1,'estimate',7,'A','2025-01-01')"))
    command.upgrade(cfg,'0007')
    with engine.connect() as db:
      assert db.execute(text('SELECT hours FROM workload_entries')).scalar_one()==7
      assert db.execute(text('SELECT count(*) FROM review_cycles')).scalar_one()==0
      assert db.execute(text('SELECT version_num FROM alembic_version')).scalar_one()=='0007'
    engine.dispose()
