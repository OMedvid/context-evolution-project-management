from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
import app.multidimensional as adaptive
from app.analytics import boundary
from app.db import get_db
from app.main import app
from app.models import AdaptiveCoverage, ContextVersion
from demo_multidimensional import create_demo


def test_demo_api_replay_and_decisions(tmp_path, monkeypatch):
    path=create_demo(tmp_path/'adaptive.db')
    engine=create_engine(f'sqlite:///{path.as_posix()}',connect_args={'check_same_thread':False})
    sessions=sessionmaker(bind=engine,expire_on_commit=False)
    def override():
        with sessions() as db: yield db
    app.dependency_overrides[get_db]=override
    try:
      with TestClient(app) as c:
        base='/api/projects/1/adaptive'; runs=c.get(base+'/runs').json(); run=runs[0]; original=run
        rows=run['results']; q=[r for r in rows if r['component']=='Q']; l=[r for r in rows if r['component']=='L']; f=[r for r in rows if r['component']=='F']; t=[r for r in rows if r['component']=='T']; comm=[r for r in rows if r['component']=='C']
        assert q[0]['x']==.8 and q[4]['signal'] and q[7]['candidate']['value']==.48
        assert q[8]['baseline']==.8 and q[9]['baseline']==.48 and q[9]['applied_decisions']==[1]
        assert l[3]['x']==1.2 and l[3]['deviation']==pytest.approx(.4) and l[4]['signal']
        assert l[6]['reasons'] and not l[6]['signal'] and l[6]['theta']==l[5]['theta']
        assert comm[4]['denominator']==2 and comm[4]['reasons']
        assert t[4]['signal'] and f[4]['signal'] and all(r['baseline']==.1 for r in f)
        reproduced=adaptive.replay(run['snapshot'])
        assert reproduced==[{k:v for k,v in row.items() if k!='candidate_record'} for row in rows]
        assert c.get(base+'/runs').json()[0]==original
        candidate=q[8]['candidate_record']; payload={'candidate_id':candidate['id'],'component':'Q','decision':'accept','author':'A','justification':'J','idempotency_key':'x'}
        assert c.post(base+'/decisions',json=payload).status_code==201
        assert c.post(base+'/decisions',json=payload).status_code==201
        assert c.post(base+'/decisions',json={**payload,'decision':'keep'}).status_code==409
        assert c.post(base+'/decisions',json={**payload,'idempotency_key':'other'}).status_code==409
        assert c.post(base+'/decisions',json={**payload,'component':'T','idempotency_key':'wrong'}).status_code==404
        other=c.post('/api/projects',json={'name':'Other','stage':'S'}).json()['id']
        assert c.post(f'/api/projects/{other}/adaptive/decisions',json={**payload,'idempotency_key':'cross'}).status_code==404
        assert c.get(base+'/runs').json()[0]==original
        skipped=c.post(base+'/runs',json={'period_ids':[r['period']['id'] for i,r in enumerate(q) if i != 6]})
        assert skipped.status_code==201, skipped.text
        after_gap=next(r for r in skipped.json()['results'] if r['component']=='Q' and r['period']['id']==q[7]['period']['id'])
        assert after_gap['gap'] and after_gap['streak']==1 and after_gap['candidate'] is None
        too_late=c.post(base+'/runs',json={'period_ids':[q[9]['period']['id']]})
        assert too_late.status_code==422 and 'попередні придатні періоди' in too_late.json()['detail']
        with sessions.begin() as db:
            second=db.scalar(select(ContextVersion).where(ContextVersion.project_id==1,ContextVersion.version==2))
            second.effective_at += timedelta(days=2)
            db.get(AdaptiveCoverage,'C').started_at=second.effective_at
        fresh=c.post(base+'/runs',json={'period_ids':[r['period']['id'] for r in q]})
        assert fresh.status_code==201, fresh.text
        mixed=[r for r in fresh.json()['results'] if r['period']['id']==q[5]['period']['id']]
        assert all(r['reasons'] and r['status']=='ineligible' for r in mixed)
        assert next(r for r in fresh.json()['results'] if r['component']=='C' and r['period']['id']==q[0]['period']['id'])['reasons']
        assert next(r for r in c.get(base+'/runs').json() if r['id']==original['id'])==original
        lc=l[9]['candidate_record']
        assert lc is not None
        lp={'candidate_id':lc['id'],'component':'L','decision':'keep','author':'A','justification':'J'}
        def send(i):
            with TestClient(app) as separate:
                return separate.post(base+'/decisions',json={**lp,'idempotency_key':f'parallel-{i}'}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses=list(pool.map(send, range(2)))
        assert sorted(statuses)==[201,409]
        with sessions.begin() as db:
            previous=db.scalar(select(ContextVersion).where(ContextVersion.project_id==1).order_by(ContextVersion.version.desc()))
            db.add(ContextVersion(project_id=1,version=3,previous_id=previous.id,stage='нова',conditions='',reason='тест',team_snapshot='[]'))
        stale=c.post(base+'/decisions',json={**payload,'component':'T','candidate_id':t[7]['candidate_record']['id'],'idempotency_key':'stale'})
        assert stale.status_code==409 and 'контекст' in stale.json()['detail'].lower()
    finally: app.dependency_overrides.pop(get_db,None); engine.dispose()

import pytest

