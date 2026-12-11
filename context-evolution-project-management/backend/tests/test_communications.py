from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from app.db import Base, get_db
from app.main import app
from app.models import WorkRequest, WorkRequestEvent
from app.analytics import boundary
from zoneinfo import ZoneInfo


def test_requests_end_to_end(tmp_path):
    engine=create_engine(f"sqlite:///{tmp_path / 'requests.db'}",connect_args={'check_same_thread':False});Base.metadata.create_all(engine)
    sessions=sessionmaker(bind=engine,expire_on_commit=False)
    def override():
        with sessions() as db: yield db
    app.dependency_overrides[get_db]=override
    try:
      with TestClient(app) as c:
        p=c.post('/api/projects',json={'name':'P','stage':'S'}).json()['id'];q=c.post('/api/projects',json={'name':'Q','stage':'S'}).json()['id']
        m=c.post('/api/members',json={'name':'A'}).json()['id'];a=c.post(f'/api/projects/{p}/team',json={'member_id':m,'role':'performer'}).json()['id']
        n=c.post('/api/members',json={'name':'B'}).json()['id'];b=c.post(f'/api/projects/{p}/team',json={'member_id':n,'role':'performer'}).json()['id']
        other=c.post(f'/api/projects/{q}/team',json={'member_id':m,'role':'performer'}).json()['id']
        t=c.post(f'/api/projects/{p}/tasks',json={'name':'T','initial_due_date':'2030-01-01','status':'todo'}).json()['id']
        base=f'/api/projects/{p}/requests'; today=datetime.now(ZoneInfo('Europe/Kyiv')).date()
        period=c.post(f'/api/projects/{p}/periods',json={'name':'P','start_date':str(today-timedelta(days=2)),'end_date':str(today-timedelta(days=1))}).json()['id']
        future=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()
        def new(key):
            payload={'task_id':t,'author_participation_id':a,'recipient_participation_id':b,'kind':'help','subject':key,'body':'content','deadline':future,'author':'A','idempotency_key':key}
            response=c.post(base,json=payload);assert response.status_code==201,response.text
            assert c.post(base,json=payload).json()['id']==response.json()['id']
            assert c.post(base,json={**payload,'recipient_participation_id':other,'idempotency_key':key+'x'}).status_code==422
            return response.json()['id']
        def event(rid,key,kind,body=''):
            return c.post(f'{base}/{rid}/events',json={'kind':kind,'body':body,'author':'B','idempotency_key':key})
        one=new('one'); assert event(one,'close-early','close').status_code==409
        assert event(one,'blank','reply','  ').status_code==422
        first=event(one,'reply','reply','answer');assert first.status_code==201
        assert event(one,'reply','reply','answer').json()==first.json()
        assert event(one,'reply','reply','changed').status_code==409
        assert event(one,'close','close').status_code==201
        assert event(one,'late','reply','no').status_code==409
        cancel=new('cancel');assert event(cancel,'cancel-e','cancel','reason').status_code==201
        assert event(cancel,'cancel-r','reply','no').status_code==409
        assert c.post(f'/api/projects/{q}/requests/{one}/events',json={'kind':'reply','body':'x','author':'X','idempotency_key':'z'}).status_code==404
        # Place synthetic events on both sides of a closed period boundary, including exact deadline equality.
        late=new('late-response'); awaiting=new('unanswered'); early=new('excluded'); equal=new('equal'); after=new('cancel-after')
        start=boundary(today-timedelta(days=2)); end=boundary(today); deadline=start+timedelta(hours=10)
        for rid,k in [(late,'late-r'),(early,'early-c'),(equal,'equal-c'),(after,'after-c')]:
            kind='reply' if rid==late else 'cancel';assert event(rid,k,kind,'x').status_code==201
        with sessions.begin() as db:
          for rid in (one,cancel,late,awaiting,early,equal,after):
            r=db.get(WorkRequest,rid);r.created_at=start+timedelta(hours=1);r.deadline=deadline
          for e in db.scalars(select(WorkRequestEvent)):
            if e.request_id==one: e.occurred_at=deadline if e.kind=='reply' else deadline+timedelta(minutes=1)
            elif e.request_id==cancel: e.occurred_at=deadline+timedelta(hours=1)
            elif e.request_id==late: e.occurred_at=end+timedelta(hours=1)
            elif e.request_id==early: e.occurred_at=deadline-timedelta(seconds=1)
            elif e.request_id==equal: e.occurred_at=deadline
            elif e.request_id==after: e.occurred_at=deadline+timedelta(seconds=1)
        run=c.post(f'{base}/analysis/runs/{period}').json()
        assert (run['result']['numerator'],run['result']['denominator'],run['result']['excluded'],run['result']['unanswered'])==(1,5,2,4)
        assert run['result']['median_response_hours']==9
        assert event(awaiting,'new-response','reply','answer').status_code==201
        assert next(x for x in c.get(f'{base}/analysis/runs').json() if x['id']==run['id'])==run
        assert c.post(f'/api/participations/{b}/end').status_code==200
        assert next(x for x in c.get(base).json() if x['id']==one)['recipient_ended']
    finally: app.dependency_overrides.clear();engine.dispose()


def test_upgrade_0007_preserves_existing_data(tmp_path,monkeypatch):
    from alembic import command
    from alembic.config import Config
    import app.db as db_module
    url=f"sqlite:///{tmp_path / 'migration.db'}";monkeypatch.setattr(db_module,'DATABASE_URL',url)
    cfg=Config('alembic.ini');command.upgrade(cfg,'0007');engine=create_engine(url)
    with engine.begin() as db:
      db.execute(text("INSERT INTO projects (id,name,description,stage,conditions,created_at) VALUES (1,'P','','S','','2025-01-01')"))
      db.execute(text("INSERT INTO tasks (id,project_id,name,initial_due_date,due_date,status,created_at) VALUES (1,1,'T','2025-01-01','2025-01-01','todo','2025-01-01')"))
      db.execute(text("INSERT INTO workload_entries (project_id,kind,hours,author,created_at) VALUES (1,'estimate',7,'A','2025-01-01')"))
      db.execute(text("INSERT INTO review_cycles (project_id,task_id,author,comment,submitted_at,idempotency_key) VALUES (1,1,'A','','2025-01-01','key')"))
      db.execute(text("INSERT INTO analysis_runs (project_id,input_hash,algorithm,parameters,input_snapshot,calculated_at) VALUES (1,'hash','old','{}','{}','2025-01-01')"))
    command.upgrade(cfg,'head')
    with engine.connect() as db:
      for table in ('workload_entries','review_cycles','analysis_runs'): assert db.execute(text(f'SELECT count(*) FROM {table}')).scalar_one()==1
      assert db.execute(text('SELECT count(*) FROM work_requests')).scalar_one()==0
    engine.dispose()
