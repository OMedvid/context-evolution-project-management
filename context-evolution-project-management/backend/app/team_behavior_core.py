"""Descriptive team metrics over already selected observations; no persistence or UI."""
from collections import Counter
from datetime import datetime
from statistics import median


def workload(rows):
    """Rows: member_id, planned_hours (None if unobserved), capacity_hours (None if absent)."""
    members = []
    for row in rows:
        planned, capacity = row['planned_hours'], row['capacity_hours']
        if any(x is not None and x < 0 for x in (planned, capacity)):
            raise ValueError('hours must be nonnegative')
        if planned is None or capacity is None:
            state, value = 'no_data', None
        elif capacity == 0:
            state, value = ('zero_capacity_with_work' if planned > 0 else 'zero_capacity'), None
        else:
            state, value = 'available', planned / capacity
        members.append({**row, 'state': state, 'value': value})
    complete = all(m['state'] == 'available' or m['state'] in ('zero_capacity', 'zero_capacity_with_work') for m in members)
    planned = sum(m['planned_hours'] for m in members) if members and complete else None
    capacity = sum(m['capacity_hours'] for m in members) if members and complete else None
    return {'members': members, 'planned_hours': planned, 'capacity_hours': capacity,
            'value': planned / capacity if capacity else None,
            'state': 'no_data' if not complete or not members else ('available' if capacity else ('zero_capacity_with_work' if planned else 'zero_capacity'))}


def quality(decisions, start, end):
    """Decisions are (task_id, timestamp, accepted); attribute each task to its first decision."""
    first = {}
    for task_id, at, accepted in sorted(decisions, key=lambda x: x[1]):
        first.setdefault(task_id, (at, accepted))
    selected = [accepted for at, accepted in first.values() if start <= at < end]
    numerator, denominator = sum(selected), len(selected)
    return {'numerator': numerator, 'denominator': denominator,
            'value': numerator / denominator if denominator else None}


def communications(requests, start, end, as_of):
    """First replies and cancellations at/after the cutoff are not yet observed."""
    selected = [r for r in requests if r['created_at'] < as_of and r['deadline'] is not None
                and start <= r['deadline'] < end and r['deadline'] <= as_of]
    eligible = [r for r in selected if not (r['cancelled_at'] is not None
                and r['cancelled_at'] < as_of and r['cancelled_at'] <= r['deadline'])]
    responded = [r for r in eligible if r['responded_at'] is not None and r['responded_at'] < as_of]
    on_time = sum(r['responded_at'] <= r['deadline'] for r in responded)
    durations = [(r['responded_at'] - r['created_at']).total_seconds() / 3600 for r in responded]
    return {'numerator': on_time, 'denominator': len(eligible),
            'value': on_time / len(eligible) if eligible else None,
            'median_response_hours': median(durations) if durations else None,
            'unanswered': len(eligible) - len(responded)}


def blockages(intervals, start, end, as_of, unfinished_task_ids):
    """Clip half-open intervals at the reporting boundary and calculation time."""
    upper = min(end, as_of)
    hours = 0.0
    tasks, categories = set(), Counter()
    for item in intervals:
        lo, hi = max(start, item['start']), min(upper, item['end'] or upper)
        if lo >= hi:
            continue
        tasks.add(item['task_id'])
        duration = (hi - lo).total_seconds() / 3600
        hours += duration
        categories[item['category']] += duration
    denominator = len(unfinished_task_ids)
    numerator = len(tasks & set(unfinished_task_ids))
    return {'blocked_tasks': len(tasks), 'calendar_hours': hours, 'category_hours': dict(categories),
            'numerator': numerator, 'denominator': denominator,
            'value': numerator / denominator if denominator else None}


def replay_blockage_snapshot(snapshot):
    """Reproduce task-hours from an immutable UTC snapshot, with status and context splits."""
    from collections import defaultdict
    from datetime import datetime
    def dt(x): return datetime.fromisoformat(x.replace('Z', '+00:00'))
    start, cutoff = dt(snapshot['start']), dt(snapshot['cutoff'])
    contexts = sorted(snapshot['contexts'], key=lambda c: (dt(c['effective_at']), c['version']))
    blocks = snapshot['blockages']
    categories, by_context = {}, defaultdict(float)
    denominator, affected, excluded = set(), set(), []
    hours = 0.0
    for task in snapshot['tasks']:
        created = dt(task['created_at'])
        events = sorted(task['events'], key=lambda e: (dt(e['occurred_at']), e['id']))
        if created >= cutoff: continue
        valid = (bool(events) and events[0]['old_value'] is None and
                 all(e['new_value'] in ('todo','in_progress','blocked','done') for e in events) and
                 all(dt(e['occurred_at']) >= created for e in events) and
                 all(events[i]['old_value'] == events[i-1]['new_value'] for i in range(1,len(events))))
        if not valid:
            excluded.append({'task_id':task['id'],'name':task['name'],'reason':'Неповна або непослідовна історія статусів'})
            continue
        intervals=[]
        for i,event in enumerate(events):
            lo=max(start, created, dt(event['occurred_at']))
            hi=min(cutoff, dt(events[i+1]['occurred_at']) if i+1<len(events) else cutoff)
            if event['new_value']!='done' and lo<hi: intervals.append((lo,hi))
        if not intervals: continue
        denominator.add(task['id'])
        for block in blocks:
            if block['task_id'] != task['id']: continue
            for il,ih in intervals:
                lo=max(il,dt(block['started_at'])); hi=min(ih,dt(block['ended_at']) if block['ended_at'] else cutoff)
                if lo>=hi: continue
                affected.add(task['id']);duration=(hi-lo).total_seconds()/3600;hours+=duration
                cat=categories.setdefault(block['category'],{'calendar_task_hours':0.0,'task_ids':set()})
                cat['calendar_task_hours']+=duration;cat['task_ids'].add(task['id'])
                boundaries=[lo]+[dt(c['effective_at']) for c in contexts if lo<dt(c['effective_at'])<hi]+[hi]
                for left,right in zip(boundaries,boundaries[1:]):
                    prior=[c for c in contexts if dt(c['effective_at'])<=left]
                    key=str(prior[-1]['id']) if prior else 'unknown'
                    by_context[key]+=(right-left).total_seconds()/3600
    return {'blocked_tasks':len(affected),'calendar_task_hours':hours,'numerator':len(affected),
            'denominator':len(denominator),'value':len(affected)/len(denominator) if denominator else None,
            'categories':{k:{'calendar_task_hours':v['calendar_task_hours'],'task_count':len(v['task_ids'])} for k,v in categories.items()},
            'context_hours':dict(by_context),'excluded_tasks':excluded}


def blockage_result_from_snapshot(snapshot):
    """Reconstruct the complete saved result solely from the frozen input."""
    result = replay_blockage_snapshot(snapshot)
    result.update({key: snapshot[key] for key in ('period', 'cutoff', 'preliminary', 'observation_start', 'coverage')})
    return result
