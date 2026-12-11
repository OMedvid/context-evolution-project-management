"""Deterministic recommendation rules over saved results and saved input evidence."""
from datetime import datetime

VERSION = 'adaptive-rules-1'
def version(component): return 'adaptive-rules-2-F' if component == 'F' else VERSION
RULES = {
 'T': ('Переглянути несвоєчасні завдання', ['Переглянути історію несвоєчасних завдань.', 'Уточнити зазначені перешкоди та потребу в коригуванні плану.']),
 'L': ('Перевірити планове навантаження', ['Перевірити оцінки й доступну місткість.', 'Переглянути розподіл і пріоритети.']),
 'Q': ('Переглянути повернення з першої перевірки', ['Переглянути перші повернення та зазначені причини.', 'Уточнити критерії прийняття та вимоги.']),
 'C': ('Переглянути несвоєчасні відповіді', ['Перевірити прострочені й запізнілі запити та адресатів.', 'Уточнити погоджені строки та чергу очікування.']),
 'F': ('Переглянути заблоковані завдання', ['Перевірити інтервали, зазначені категорії та залежності.', 'Обговорити можливі дії зі зняття перешкод.'])}

def dt(s): return datetime.fromisoformat(s.replace('Z','+00:00'))
def number(v): return f'{100*v:.2f}'.rstrip('0').rstrip('.').replace('.',',')

def blockage_details(data):
    """Partition frozen block intervals by the same valid unfinished status intervals as F."""
    start, cutoff = dt(data['start']), dt(data['cutoff'])
    tasks = {t['id']:t for t in data['tasks']}; rows=[]
    for b in data['blockages']:
        lo=max(start,dt(b['started_at'])); hi=min(cutoff,dt(b['ended_at']) if b.get('ended_at') else cutoff)
        if lo>=hi: continue
        task=tasks.get(b['task_id'])
        if task is None: raise ValueError('missing task history')
        created=dt(task['created_at']); events=sorted(task['events'],key=lambda e:(dt(e['occurred_at']),e['id']))
        valid=(bool(events) and events[0]['old_value'] is None and all(e['new_value'] in ('todo','in_progress','blocked','done') for e in events)
               and all(dt(e['occurred_at'])>=created for e in events) and all(events[i]['old_value']==events[i-1]['new_value'] for i in range(1,len(events))))
        if not valid:
            pieces=[(lo,hi,'Виключено','Неповна або непослідовна історія статусів')]
        else:
            intervals=[]
            for i,e in enumerate(events):
                left=max(start,created,dt(e['occurred_at'])); right=min(cutoff,dt(events[i+1]['occurred_at']) if i+1<len(events) else cutoff)
                if e['new_value']!='done' and left<right: intervals.append((left,right))
            boundaries=sorted({lo,hi} | {max(lo,a) for a,z in intervals if a<hi and z>lo} | {min(hi,z) for a,z in intervals if a<hi and z>lo})
            pieces=[]
            for left,right in zip(boundaries,boundaries[1:]):
                included=any(a<=left and right<=z for a,z in intervals)
                pieces.append((left,right,'У чисельнику і тривалості' if included else 'Додатковий перетин',None if included else 'Поза інтервалом незавершеного статусу'))
        for left,right,kind,reason in pieces:
            rows.append({'Завдання №':b['task_id'],'Блокування №':b.get('id'),'Склад показника':kind,'Причина виключення':reason,
                'Категорія':b.get('category'),'Зазначена причина':b.get('explanation'),'Початок':left.isoformat(),
                'Кінець':right.isoformat(),'Години':round((right-left).total_seconds()/3600,8)})
    return rows

def details(component, profile):
    if not profile or not isinstance(profile.get('inputs'), dict):
        return [], 'Деталізація відсутня в історичному знімку.'
    inputs=profile['inputs']; data=inputs.get(component)
    if not isinstance(data, dict): return [], 'Деталізація компонента відсутня в історичному знімку.'
    try:
        start,end=dt(profile['start']),dt(profile['end'])
        if component=='T':
            blocks=inputs.get('F',{}).get('blockages')
            rows=[{'Завдання':t.get('name'), 'Початковий строк':t.get('initial_due_date'), 'Історія статусів':'; '.join(f"{e.get('occurred_at')}: {e.get('new_value')}" for e in t.get('history',[])),
                   'Зазначені перешкоди':'; '.join(b.get('explanation','') for b in (blocks or []) if b.get('task_id')==t.get('id')) or 'Немає у знімку'} for t in data['tasks'] if t.get('eligible') and t.get('on_time') is False]
            return rows, None if blocks is not None else 'Знімок не містить історичних записів блокувань.'
        if component=='L':
            return [{'Учасник':m.get('name'), 'Планові години':m.get('planned_hours'), 'Місткість, год':m.get('capacity_hours')} for m in data['members']], None
        if component=='Q':
            cycles=data['cycles']; pairs=sorted(((c,c['decision']) for c in cycles if c.get('decision')), key=lambda pair:(dt(pair[1]['decided_at']),pair[1]['id']))
            seen=set(); result=[]
            for c,d in pairs:
                if c['task_id'] in seen: continue
                seen.add(c['task_id'])
                if start<=dt(d['decided_at'])<end and d['outcome']=='returned':
                    result.append({'Завдання':data.get('task_names',{}).get(str(c['task_id']),str(c['task_id'])),'Час рішення':d['decided_at'],'Зазначена причина':d.get('reason') or 'Не зазначено'})
            return result,None
        if component=='C':
            result=[]
            for r in data['requests']:
                deadline=dt(r['deadline'])
                if not start<=deadline<end: continue
                events=r['events']; reply=next((e for e in events if e['kind']=='reply'),None); cancel=next((e for e in events if e['kind']=='cancel'),None)
                if cancel and dt(cancel['occurred_at'])<=deadline: continue
                if not reply or dt(reply['occurred_at'])>deadline:
                    result.append({'Запит':r.get('subject'),'Адресат':r.get('recipient_name'),'Строк':r['deadline'],'Перша відповідь':reply['occurred_at'] if reply else 'Немає на межі періоду'})
            return result,None
        return blockage_details(data),'Чисельник рахує різні завдання з включеними інтервалами; години підсумовуються за інтервалами.'
    except (KeyError, TypeError, ValueError):
        return [], 'Потрібні історичні деталі відсутні або неповні у знімку.'

def generate(row, snapshot, run_id, result_id, project_id=None):
    if not row.get('signal') or row.get('status')=='ineligible' or row.get('reasons'): return None
    k=row['component']; params=snapshot['parameters'][k]
    profile=next((p for p in snapshot.get('profiles',[]) if p.get('period',{}).get('id')==row['period']['id']),None)
    table,limitation=details(k,profile)
    # baseline is the actual comparison base after any effective decision;
    # baseline_previous is the state before applying that decision.
    base=row['baseline']; x=row['x']; direction='зростання' if k in ('L','F') else 'зниження'
    evidence={'project_id':project_id,'run_id':run_id,'result_id':result_id,'component':k,'period':row['period'],'context_id':row.get('context_id'),
              'contexts':profile.get('contexts',[]) if profile else [],'algorithm':snapshot['algorithm'],'rule_version':version(k),
              'x':x,'baseline':base,'baseline_previous':row.get('baseline_previous'),'deviation':row['deviation'],
              'direction':direction,'delta':params['delta'],'streak':row['streak'],'k':params['k'],
              'numerator':row['numerator'],'denominator':row['denominator'],'applied_decisions':row.get('applied_decisions',[]),
              'details':table,'limitation':limitation}
    explanation=(f"Компонент {k}: {direction}, x = {number(x)}%, база B = {number(base)}%, "
      f"відхилення {number(row['deviation'])} в. п. за порогу {number(params['delta'])} в. п.; "
      f"серія {row['streak']} за необхідних {params['k']}. "
      f"Чисельник / знаменник: {row['numerator']} / {row['denominator']}. Причину слід уточнити.")
    if k=='L':
        explanation += ' Зростання планового навантаження не доводить погіршення роботи.'
        if x>1: explanation += ' Планові години перевищують внесену доступну місткість.'
    return {'title':RULES[k][0], 'steps':RULES[k][1], 'explanation':explanation,'evidence':evidence}
