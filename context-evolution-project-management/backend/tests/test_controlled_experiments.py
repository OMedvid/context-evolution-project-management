from datetime import date, timedelta
from dataclasses import fields
import sys
from pathlib import Path

from app.analytics_core import Parameters
from app.controlled_core import ControlledState, update_controlled

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'experiments'))
import engine
from controlled_adapter import calculate_controlled, event_intervals
import controlled_run
import app.experiments_view as viewer
from fastapi.testclient import TestClient
from app.main import app


def test_v2_adapter_is_kernel_and_policy_is_label_free():
    data=engine.generate('S6', 42)
    altered=[{**r,'p':0,'problem':not r['problem'],'episode':None} for r in data]
    observations=engine.visible(data)
    assert [f.name for f in fields(engine.Observation)] == ['period','n_eligible','n_on_time','context']
    assert observations == engine.visible(altered)
    fixed, no_events=calculate_controlled(observations, Parameters())
    policy, events=calculate_controlled(observations, Parameters(), unconditional=True)
    assert (policy,events) == calculate_controlled(engine.visible(altered), Parameters(), unconditional=True)
    assert not no_events and len(events)==1 and events[0]['synthetic']
    assert events[0]['formed_period']==18 and events[0]['effective_period']==19
    assert all(r['baseline']==fixed[0]['baseline'] for r in fixed)
    assert [r['signal'] for r in policy[:18]] == [r['signal'] for r in fixed[:18]]
    assert [r['baseline'] for r in policy[:18]] == [r['baseline'] for r in fixed[:18]]
    assert policy[18]['baseline'] == events[0]['candidate']['value']
    event_intervals(observations,policy,events)
    assert (events[0]['before_periods'],events[0]['after_periods']) == (3,22)
    state=ControlledState()
    for obs, row in zip(observations,fixed):
        start=date(2025,1,6)+timedelta(days=(obs.period-1)*7)
        state,r=update_controlled(state,start=start,end=start+timedelta(days=6),period_id=obs.period,
            eligible=obs.n_eligible,on_time=obs.n_on_time,context_status='known',context_id=obs.context,params=Parameters())
        for key in ('x','theta','baseline','signal','status','streak'):
            assert row[key] == r[key]


def test_all_methods_same_visible_inputs_and_reproducibility():
    data=engine.generate('S7',2000)
    a=controlled_run.calculate_all(data); b=controlled_run.calculate_all(data)
    assert a == b
    for rows,_ in a.values():
        assert [r['x'] for r in rows] == [d['x'] for d in data]
        assert all(not r['sufficient'] for r in rows[15:18])


def test_acceptance_waits_for_sufficient_period_and_repeats_per_context():
    obs=[engine.Observation(i, 3 if i==9 else 20, 1 if i==9 else (16 if i<6 else 10),
                            1 if i<6 else 2 if i<11 else 3) for i in range(1,16)]
    rows,events=calculate_controlled(obs,Parameters(),unconditional=True)
    assert [(e['formed_period'],e['effective_period']) for e in events] == [(8,10),(13,14)]
    assert rows[8]['baseline']==.8 and not rows[8]['applied_decisions']
    assert rows[9]['baseline']==.5 and rows[13]['baseline']==.5


def test_legacy_archived_run_matches_all_methods():
    old=controlled_run.load_old()
    for dataset in old['datasets']:
        controlled_run.verify_legacy(old,dataset['scenario'],dataset['seed'],controlled_run.calculate_all(dataset['observations']),dataset['observations'])


def test_new_run_is_readable_in_existing_experiments_api(tmp_path, monkeypatch):
    import json
    folder=tmp_path/'verification-20261122T134245220549Z'; folder.mkdir()
    config={'mode':'verification'}
    (folder/'manifest.json').write_text(json.dumps({'config':config,'summary':[]}),encoding='utf8')
    data={'config':config,'datasets':[{'scenario':'S1','seed':2000,'observations':[]}],
          'period_columns':['period','baseline'],
          'series':[{'scenario':'S1','seed':2000,'method':'controlled_accept',
                     'parameters':{'alpha':.2,'delta':.15,'k':2},'periods':[[1,.8]],'events':[]}]}
    (folder/'results.json').write_text(json.dumps(data),encoding='utf8')
    monkeypatch.setattr(viewer,'RESULTS',tmp_path)
    with TestClient(app) as client:
        assert client.get('/api/experiments/runs').json()[0]['id']==folder.name
        res=client.get(f'/api/experiments/runs/{folder.name}/series?scenario=S1&method=controlled_accept&seed=2000')
        assert res.status_code==200 and res.json()['series']['periods'][0]['baseline']==.8
