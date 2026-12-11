from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, delete
from sqlalchemy.orm import sessionmaker
from app.db import get_db
from app.main import app
from app.models import Task, AdaptiveDecision, AdaptiveRecommendation
from app.adaptive_recommendation_rules import generate
from demo_multidimensional import create_demo


def test_actual_comparison_baseline_and_unavailable_details():
    row={'component':'Q','signal':True,'status':'updated','reasons':[],'period':{'id':1},'context_id':1,'x':.5,'baseline_previous':.8,'baseline':.7,'deviation':.2,'streak':2,'numerator':5,'denominator':10,'applied_decisions':[1]}
    snapshot={'algorithm':'multidimensional_controlled_ewma_v1','parameters':{'Q':{'delta':.15,'k':2}},'profiles':[]}
    rec=generate(row,snapshot,1,2)
    assert rec['evidence']['baseline']==.7 and '70%' in rec['explanation'] and rec['evidence']['limitation']
    assert generate({**row,'reasons':['no history']},snapshot,1,2) is None
    assert generate({**row,'signal':False},snapshot,1,2) is None


def test_api_recommendations_snapshot_history_and_concurrency(tmp_path):
    path=create_demo(tmp_path/'demo.db');engine=create_engine(f'sqlite:///{path.as_posix()}',connect_args={'check_same_thread':False})
    sessions=sessionmaker(bind=engine,expire_on_commit=False)
    def override():
        with sessions() as db: yield db
    app.dependency_overrides[get_db]=override
    try:
      with TestClient(app) as client:
        base='/api/projects/1/adaptive';url=base+'/runs/2/recommendations'
        with sessions.begin() as db: db.execute(delete(AdaptiveRecommendation))
        def first_generation(_):
            with TestClient(app) as c:return c.post(url).status_code
        with ThreadPoolExecutor(max_workers=2) as pool: assert list(pool.map(first_generation,range(2)))==[200,200]
        recs=client.get(url).json(); assert {r['component'] for r in recs}=={'T','L','Q','C','F'}
        assert len({(r['result_id'],r['rule_version']) for r in recs})==len(recs)
        for rec in recs:
            ev=rec['evidence']; sign=1 if rec['component'] in ('L','F') else -1
            assert abs(ev['deviation']-sign*(ev['x']-ev['baseline']))<1e-9
            assert ev['streak']>=ev['k'] and ev['deviation']>=ev['delta']
            assert ev['run_id']==2 and ev['details']
        assert all(not (r['component']=='L' and r['evidence']['period']['name']=='Період 7') for r in recs)
        assert all(not (r['component']=='C' and r['evidence']['period']['name']=='Період 5') for r in recs)
        l=next(r for r in recs if r['component']=='L');assert l['evidence']['x']==1.2 and 'перевищують' in l['explanation']
        original=deepcopy(recs)
        def regenerate(_):
            with TestClient(app) as c:return c.post(url).status_code
        with ThreadPoolExecutor(max_workers=2) as pool: assert list(pool.map(regenerate,range(2)))==[200,200]
        assert client.get(url).json()==original
        rec=next(r for r in recs if r['component']=='Q');endpoint=base+f"/recommendations/{rec['id']}"
        before=client.get(base+'/decisions').json()
        payload={'decision':'accepted','author':'Тест','comment':'Обговорити з командою','idempotency_key':'decision-1'}
        decision=client.post(endpoint+'/decisions',json=payload);assert decision.status_code==200
        assert client.post(endpoint+'/decisions',json=payload).json()==decision.json()
        assert client.post(endpoint+'/decisions',json={**payload,'decision':'rejected'}).status_code==409
        assert client.get(base+'/decisions').json()==before
        out={'status':'started','author':'Тест','description':'Обговорення розпочато','idempotency_key':'outcome-1'}
        outurl=endpoint+f"/decisions/{decision.json()['id']}/outcomes"
        assert client.post(outurl,json=out).status_code==200
        assert len(client.post(outurl,json=out).json()['outcomes'])==1
        assert client.post(outurl,json={**out,'status':'completed'}).status_code==409
        with sessions.begin() as db:
            task=db.scalar(select(Task).order_by(Task.id));task.name='Змінене поточне завдання'
        current=client.get(url).json();unchanged=next(r for r in current if r['id']==l['id']);assert unchanged==l
        other=client.post('/api/projects',json={'name':'other','stage':'other'}).json()['id']
        assert client.get(f'/api/projects/{other}/adaptive/runs/2/recommendations').status_code==404
        assert client.post(f'/api/projects/{other}/adaptive/recommendations/{rec["id"]}/decisions',json=payload).status_code==404
        rejected=client.post(endpoint+'/decisions',json={**payload,'decision':'rejected','idempotency_key':'decision-2'});assert rejected.status_code==200
        assert client.post(outurl,json={**out,'idempotency_key':'outcome-2'}).status_code==409
    finally:app.dependency_overrides.pop(get_db,None);engine.dispose()


def test_upgrade_0011_preserves_existing_recommendations_and_adaptive_data(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    import app.db
    url=f"sqlite:///{(tmp_path/'migration.db').as_posix()}";monkeypatch.setattr(app.db,'DATABASE_URL',url)
    cfg=Config('alembic.ini');command.upgrade(cfg,'0011');engine=create_engine(url)
    with engine.begin() as db:
        db.execute(text("INSERT INTO projects(id,name,description,stage,conditions,created_at) VALUES (1,'P','','S','','2025-01-01')"))
        db.execute(text("INSERT INTO analysis_runs(id,project_id,input_hash,algorithm,parameters,input_snapshot,calculated_at) VALUES (1,1,'old','v1','{}','{}','2025-01-01')"))
        db.execute(text("INSERT INTO analysis_results(id,run_id,period_id,result_json) VALUES (1,1,1,'{}')"))
        db.execute(text("INSERT INTO recommendations(id,project_id,result_id,rule_code,rule_version,title,explanation,steps,evidence,created_at) VALUES (1,1,1,'r','1','t','old','[]','{}','2025-01-01')"))
        db.execute(text("INSERT INTO adaptive_runs(id,project_id,algorithm,input_hash,calculated_at,snapshot) VALUES (1,1,'v1','hash','2025-01-01','{}')"))
    command.upgrade(cfg,'head')
    with engine.connect() as db:
        assert db.execute(text('SELECT explanation FROM recommendations')).scalar_one()=='old'
        assert db.execute(text('SELECT snapshot FROM adaptive_runs')).scalar_one()=='{}'
        assert db.execute(text('SELECT count(*) FROM adaptive_recommendations')).scalar_one()==0
    engine.dispose()
