from app.adaptive_recommendation_rules import blockage_details,details
from app.team_behavior_core import replay_blockage_snapshot


def test_blockage_details_match_metric_and_separate_exclusions():
    snapshot={'start':'2025-01-01T00:00:00Z','cutoff':'2025-01-02T00:00:00Z','contexts':[],
     'tasks':[{'id':1,'name':'A','created_at':'2025-01-01T00:00:00Z','events':[{'id':1,'occurred_at':'2025-01-01T00:00:00Z','old_value':None,'new_value':'todo'},{'id':2,'occurred_at':'2025-01-01T12:00:00Z','old_value':'todo','new_value':'done'}]},
              {'id':2,'name':'B','created_at':'2025-01-01T00:00:00Z','events':[]}],
     'blockages':[{'id':1,'task_id':1,'started_at':'2025-01-01T10:00:00Z','ended_at':'2025-01-01T14:00:00Z','category':'technical','explanation':'A'},
                  {'id':2,'task_id':2,'started_at':'2025-01-01T10:00:00Z','ended_at':'2025-01-01T11:00:00Z','category':'technical','explanation':'B'}]}
    rows=blockage_details(snapshot); result=replay_blockage_snapshot(snapshot)
    included=[r for r in rows if r['Склад показника']=='У чисельнику і тривалості']
    assert len({r['Завдання №'] for r in included})==result['numerator']==1
    assert sum(r['Години'] for r in included)==result['calendar_task_hours']==2
    assert next(r for r in rows if r['Склад показника']=='Додатковий перетин')['Години']==2
    assert next(r for r in rows if r['Склад показника']=='Виключено')['Причина виключення']
    incomplete={**snapshot,'tasks':[]}
    profile={'start':snapshot['start'],'end':snapshot['cutoff'],'inputs':{'F':incomplete}}
    assert details('F',profile)[1]=='Потрібні історичні деталі відсутні або неповні у знімку.'
