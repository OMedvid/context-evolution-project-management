"""Reproduce a descriptive team profile solely from its frozen component inputs."""
from datetime import datetime
from .analytics_core import timeliness_rate
from .team_behavior_core import workload, quality, communications, blockage_result_from_snapshot

def dt(s): return datetime.fromisoformat(s.replace('Z','+00:00'))

def replay_profile(snapshot):
    period=snapshot['period']; start=dt(snapshot['start']); end=dt(snapshot['end']); cutoff=dt(snapshot['cutoff'])
    w=snapshot['inputs']['L']; load=workload(w['members']);load.update({'covered':sum(m['state']!='no_data' for m in load['members']),'total_members':len(load['members']),'period':period,'preliminary':snapshot['preliminary'],'cutoff':snapshot['cutoff']})
    qs=snapshot['inputs']['Q'];cycles=qs['cycles']; decision_pairs=[(c,c['decision']) for c in cycles if c['decision'] is not None]
    decision_pairs.sort(key=lambda pair:(dt(pair[1]['decided_at']),pair[1]['id']))
    first={}
    for c,d in decision_pairs:first.setdefault(c['task_id'],d)
    decisions=[(c['task_id'],dt(d['decided_at']),d['outcome']=='accepted') for c,d in decision_pairs]
    q=quality(decisions,start,cutoff); names=qs['task_names']
    q.update({'period':period,'cutoff':snapshot['cutoff'],'preliminary':snapshot['preliminary'],
      'first_decisions':[{'task_id':tid,'task_name':names.get(str(tid),names.get(tid,'')),**d} for tid,d in first.items() if start<=dt(d['decided_at'])<cutoff],
      'pending':[{'task_id':c['task_id'],'task_name':names.get(str(c['task_id']),names.get(c['task_id'],'')),'cycle_id':c['id'],'submitted_at':c['submitted_at']} for c in cycles if c['decision'] is None]})
    cs=snapshot['inputs']['C']; rows=[]
    for r in cs['requests']:
        reply=next((e for e in r['events'] if e['kind']=='reply'),None);cancel=next((e for e in r['events'] if e['kind']=='cancel'),None)
        rows.append({'id':r['id'],'created_at':dt(r['created_at']),'deadline':dt(r['deadline']),'responded_at':dt(reply['occurred_at']) if reply else None,'cancelled_at':dt(cancel['occurred_at']) if cancel else None})
    c=communications(rows,start,end,cutoff)
    excluded=[r['id'] for r in rows if start<=r['deadline']<end and r['deadline']<=cutoff and r['cancelled_at'] is not None and r['cancelled_at']<=r['deadline']]
    c.update({'excluded_ids':excluded,'excluded':len(excluded),'exclusion_reason':'Скасовано до строку або в момент строку','period':period,'cutoff':snapshot['cutoff'],'preliminary':snapshot['preliminary'],
              'open_queue':[{'id':r['id'],'subject':r['subject'],'recipient_name':r['recipient_name'],'deadline':r['deadline']} for r in cs['requests'] if r['state']=='open']})
    f=blockage_result_from_snapshot(snapshot['inputs']['F'])
    f['active_queue']=[{'id':b['id'],'task_id':b['task_id'],'category':b['category'],'explanation':b['explanation']} for b in snapshot['inputs']['F']['blockages'] if b['ended_at'] is None]
    observation=snapshot['inputs']['T']
    if observation is None: t={'value':None,'numerator':None,'denominator':None,'status':'period_not_closed','tasks':[]}
    else:
        tasks=observation['tasks'];eligible=[x for x in tasks if x['eligible']];n=sum(x['on_time'] is True for x in eligible)
        t={'value':timeliness_rate(len(eligible),n),'numerator':n,'denominator':len(eligible),'status':'available' if eligible else 'no_data','tasks':tasks}
    return {'T':t,'L':load,'Q':q,'C':c,'F':f}
