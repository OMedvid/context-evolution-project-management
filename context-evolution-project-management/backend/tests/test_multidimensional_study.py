from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments'))
from multidimensional_comparison import generate,calculate,COMPONENTS
from demo_multidimensional import create_demo
from app.main import app
from app.db import get_db
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def test_generator_and_method_initialization_decision_timing():
    for component in COMPONENTS:
        obs,labels=generate('S9',2000,component)
        assert len(obs)==len(labels)==40 and obs==generate('S9',2000,component)[0]
        for o in obs:
            assert o['numerator']>=0 and o['denominator']>0
            if component!='L': assert o['numerator']<=o['denominator']
        for method in ('A','B','C','D','E'):
            rows,events=calculate(obs,method)
            assert not rows[0]['signal'] and rows[0]['x']==rows[0]['theta']
            if method=='C':assert not rows[15]['signal']
            if method=='E':assert events[0]['formed_period']==18 and events[0]['effective_period']==19
        d1,_=calculate(obs,'D',.1);d2,_=calculate(obs,'D',.8)
        assert [r['signal'] for r in d1]==[r['signal'] for r in d2]
    obs,_=generate('S11',0,'T'); assert all(not o['eligible'] and o['denominator']==3 for o in obs[15:20])
    obs,_=generate('S12',0,'L'); assert all(obs[i-1]['numerator'] is None for i in (10,22,30))


def test_control_aggregates_come_from_real_records_via_api(tmp_path):
    path=create_demo(tmp_path/'control.db');engine=create_engine(f'sqlite:///{path.as_posix()}',connect_args={'check_same_thread':False});sessions=sessionmaker(bind=engine)
    def override():
        with sessions() as db:yield db
    app.dependency_overrides[get_db]=override
    try:
        with TestClient(app) as c:
            run=c.get('/api/projects/1/adaptive/runs').json()[0]
            rows={r['component']:r for r in run['results'] if r['period']['name']=='Період 4'}
            assert {k:(rows[k]['numerator'],rows[k]['denominator']) for k in COMPONENTS}=={'T':(5,10),'L':(48,40),'Q':(5,10),'C':(5,10),'F':(4,10)}
            assert rows['L']['x']==pytest.approx(1.2)
    finally:app.dependency_overrides.pop(get_db,None);engine.dispose()


def test_saved_metrics_count_ineligible_periods_correctly():
    import csv,gzip,json
    root=Path(__file__).resolve().parents[2]/'experiments'/'results'/'multidimensional-verification-20261126'
    counts={'tp':0,'fp':0,'fn':0,'tn':0,'eligible_problem':0,'eligible_nonproblem':0,'eligible':0,'periods':0}
    with gzip.open(root/'labels.jsonl.gz','rt',encoding='utf8') as fl, gzip.open(root/'results.jsonl.gz','rt',encoding='utf8') as fr:
        for line in fl:
            label=json.loads(line)
            series=[json.loads(next(fr)) for _ in range(5)]
            if label['scenario']!='S11' or label['component']!='T':continue
            rows=series[3]['periods'];assert series[3]['method']=='D'
            for r,l in zip(rows[1:],label['periods'][1:]):
                problem=l['problem'];sig=r['signal'];eligible=r['eligible']
                for key,condition in [('tp',sig and problem),('fp',sig and not problem),('fn',not sig and problem),('tn',not sig and not problem),('eligible_problem',eligible and problem),('eligible_nonproblem',eligible and not problem),('eligible',eligible),('periods',True)]: counts[key]+=bool(condition)
    with (root/'summary.csv').open(encoding='utf-8-sig') as f:
        summary=next(r for r in csv.DictReader(f) if r['scenario']=='S11' and r['component']=='T' and r['method']=='D')
    assert all(int(summary[k])==v for k,v in counts.items())
    assert float(summary['recall_all'])==pytest.approx(counts['tp']/(counts['tp']+counts['fn']))
    assert float(summary['recall_eligible'])==pytest.approx(counts['tp']/counts['eligible_problem'])
    assert float(summary['false_signal_rate'])==pytest.approx(counts['fp']/counts['eligible_nonproblem'])
