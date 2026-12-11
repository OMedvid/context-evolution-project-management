import csv
import json
import sys
from dataclasses import fields
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from app.analytics_core import Parameters
from app.main import app

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'experiments'))
import engine
import run as experiment_run
import app.experiments_view as viewer


def test_reproducibility_and_hidden_labels():
    data = engine.generate('S6', 42)
    assert data == engine.generate('S6', 42)
    assert data != engine.generate('S6', 43)
    assert [f.name for f in fields(engine.Observation)] == ['period','n_eligible','n_on_time','context']
    altered = [{**x, 'p':0, 'problem':not x['problem'], 'episode':None} for x in data]
    assert engine.visible(data) == engine.visible(altered)
    for method in engine.METHODS:
        assert engine.calculate(engine.visible(data),method,Parameters()) == engine.calculate(engine.visible(altered),method,Parameters())


def test_manual_metrics_episodes_and_undefined():
    data = [{'period':i, 'problem':i in (6,7), 'episode':[6,7] if i in (6,7) else None} for i in range(1,10)]
    predictions = [{'period':i, 'signal':i in (6,8), 'sufficient':True} for i in range(1,10)]
    m = engine.evaluate(data,predictions)
    assert (m['tp'],m['fp'],m['fn'],m['tn']) == (1,1,1,1)
    assert m['precision']==m['recall']==m['f1']==m['false_signal_rate']==.5
    assert m['episodes'][0]['delay']==0
    for p in predictions: p['signal']=False
    m=engine.evaluate(data,predictions)
    assert m['episodes'][0]['delay'] is None and m['precision'] is None and m['recall']==0
    assert engine.counts_to_metrics(0,0,0,2)['f1'] is None
    summary=engine.summarize([m]); assert summary['detected_rate']==0 and summary['missed_rate']==1 and summary['delay_median'] is None
    no_episode=engine.summarize([engine.evaluate([{**r,'problem':False,'episode':None} for r in data],predictions)])
    assert no_episode['detected_rate'] is None and no_episode['delay_q1'] is None


def test_context_and_insufficient_data():
    obs=[engine.Observation(i,50,40 if i<6 else 25,1 if i<6 else 2) for i in range(1,9)]
    params=Parameters()
    plain=engine.calculate(obs,'ewma',params); contextual=engine.calculate(obs,'context_ewma',params)
    assert plain[5]['status']=='updated' and contextual[5]['status']=='initialized' and contextual[5]['theta']==.5
    assert plain[6]['signal'] and not contextual[6]['signal']
    broken=obs[:6]+[engine.Observation(7,3,1,2)]+obs[7:]
    for method in engine.METHODS:
        result=engine.calculate(broken,method,params)
        assert result[6]['status']=='insufficient' and not result[6]['signal'] and result[6]['streak']==0
        gap=engine.calculate([*obs[:6],obs[7]],method,params)
        assert gap[-1]['streak'] <= 1 and not gap[-1]['signal']
    s7=engine.generate('S7',0)
    assert all(s7[i-1]['problem'] and s7[i-1]['n_eligible']==3 for i in (16,17,18))


def test_export_and_readonly_view(tmp_path, monkeypatch):
    monkeypatch.setattr(experiment_run,'RESULTS',tmp_path)
    monkeypatch.setattr(experiment_run,'SCENARIOS',('S1',))
    monkeypatch.setattr(experiment_run,'figures',lambda folder: None)
    folder=experiment_run.run('main')
    payload=json.loads((folder/'results.json').read_text(encoding='utf8'))
    assert len(payload['datasets'])==100 and len(payload['series'])==300
    source=payload['datasets'][0]['observations']
    for series in [s for s in payload['series'] if s['seed']==0]:
        assert [p[1] for p in series['periods']] == [p['x'] for p in source]
    assert len(experiment_run.parameters('sensitivity','static')) == 9
    assert len(experiment_run.parameters('sensitivity','ewma')) == 27
    assert len(list(csv.DictReader((folder/'periods.csv').open(encoding='utf-8-sig'))))==12000
    assert (folder/'summary.csv').is_file() and (folder/'report.md').is_file()
    again=experiment_run.run('main')
    assert (folder/'results.json').read_bytes() == (again/'results.json').read_bytes()
    assert (folder/'periods.csv').read_bytes() == (again/'periods.csv').read_bytes()
    monkeypatch.setattr(viewer,'RESULTS',tmp_path)
    with TestClient(app) as client:
        assert folder.name in [r['id'] for r in client.get('/api/experiments/runs').json()]
        assert client.get(f'/api/experiments/runs/{folder.name}').json()['config']['mode']=='main'
        url=f'/api/experiments/runs/{folder.name}/series?scenario=S1&method=ewma&seed=0'
        r=client.get(url); assert r.status_code==200 and len(r.json()['series']['periods'])==40
        assert client.get(f'/api/experiments/runs/{folder.name}/series?scenario=../secret&method=ewma&seed=0').status_code==422
        assert client.get('/api/experiments/runs/not-a-run').status_code==404
