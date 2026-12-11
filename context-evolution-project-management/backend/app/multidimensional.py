"""Saved, reproducible multidimensional analysis over frozen profile inputs."""
import hashlib
import json
from dataclasses import asdict
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .analytics import boundary, canonical, iso, lock, project_exists, utc
from .db import get_db
from .models import (AdaptiveCandidate, AdaptiveCoverage, AdaptiveDecision, AdaptiveResult,
                     AdaptiveRun, AnalysisPeriod, ContextVersion, Task, now)
from .multidimensional_core import COMPONENTS, METHOD, Parameters, State, update
from .team_profile import prepare_profile
from .team_profile_core import replay_profile

router = APIRouter(prefix='/api/projects/{project_id}/adaptive')

class ParamInput(BaseModel):
    alpha: float = 0.2
    delta: float = 0.15
    k: int = Field(default=2, strict=True)
    min_denominator: int = Field(default=5, strict=True, ge=5)

class RunInput(BaseModel):
    period_ids: list[int] = Field(min_length=1)
    parameters: dict[Literal['T','L','Q','C','F'], ParamInput] = Field(default_factory=lambda: {k: ParamInput() for k in COMPONENTS})

class DecisionInput(BaseModel):
    candidate_id: int
    component: Literal['T','L','Q','C','F']
    decision: Literal['accept','keep']
    author: str = Field(min_length=1, max_length=200)
    justification: str = Field(min_length=1, max_length=5000)
    idempotency_key: str = Field(min_length=1, max_length=100)
    @field_validator('author', 'justification', 'idempotency_key', mode='before')
    @classmethod
    def strip(cls, v): return v.strip() if isinstance(v, str) else v


def candidate_data(c):
    return {'id': c.id, 'project_id': c.project_id, 'run_id': c.run_id,
            'result_id': c.result_id, 'component': c.component, 'context_id': c.context_id,
            'formed_at': iso(c.formed_at), **json.loads(c.evidence)}


def decision_data(db, d):
    candidate = candidate_data(db.get(AdaptiveCandidate, d.candidate_id))
    return {'id': d.id, 'candidate_id': d.candidate_id, 'component': candidate['component'],
            'context_id': candidate['context_id'], 'candidate': candidate, 'decision': d.decision,
            'author': d.author, 'justification': d.justification,
            'idempotency_key': d.idempotency_key, 'created_at': iso(d.created_at)}


def eligibility(profile, values, coverage, params):
    """Derive eligibility from frozen system records, independently per component."""
    ctx = profile['context_status']
    reasons = {k: [] for k in COMPONENTS}
    for k in COMPONENTS:
        if profile['preliminary'] or not profile['period']['closed']:
            reasons[k].append('Період не закрито')
        if ctx != 'known': reasons[k].append('Контекст невідомий або змішаний')
    for k in ('T','Q','C','F'):
        d = values[k]['denominator']
        if d is None or d < params[k]['min_denominator']:
            reasons[k].append('Недостатній знаменник')
    if any(not t['eligible'] for t in values['T']['tasks']):
        reasons['T'].append('Неповна або непослідовна історія статусів завдань')
    l = values['L']
    if not l['total_members'] or l['covered'] != l['total_members']:
        reasons['L'].append('Неповне охоплення учасників, планів або місткості')
    if l['capacity_hours'] is None or l['capacity_hours'] <= 0:
        reasons['L'].append('Сумарна місткість відсутня або недодатна')
    for k in ('Q','C'):
        if not coverage.get(k) or coverage[k] > profile['start']:
            reasons[k].append('Період передує відомій межі системного обліку')
    if coverage.get('Q') and any(profile['task_created'].get(str(d['task_id']), '') < coverage['Q'] for d in values['Q']['first_decisions']):
        reasons['Q'].append('Історія перевірок завдання починається до межі системного обліку')
    if coverage.get('C') and any(r['created_at'] < coverage['C'] and profile['start'] <= r['deadline'] < profile['end'] for r in profile['inputs']['C']['requests']):
        reasons['C'].append('Історія запиту починається до межі системного обліку')
    if values['F']['coverage'] != 'complete':
        reasons['F'].append('Неповне охоплення історії блокувань')
    if values['F']['excluded_tasks']:
        reasons['F'].append('Неповна історія статусів частини завдань')
    return reasons


def replay(snapshot):
    states = {k: State() for k in COMPONENTS}; pending = {k: [] for k in COMPONENTS}
    events = sorted(snapshot['decisions'], key=lambda d: (d['created_at'], d['id']))
    pos = 0; rows = []
    for profile in snapshot['profiles']:
        p = profile['period']; start = date.fromisoformat(p['start_date']); end = date.fromisoformat(p['end_date'])
        values = replay_profile(profile); reasons = eligibility(profile, values, snapshot['coverage'], snapshot['parameters'])
        while pos < len(events) and datetime.fromisoformat(events[pos]['created_at'].replace('Z','+00:00')) <= boundary(start):
            event = events[pos]; pending[event['component']].append(event); pos += 1
        context_id = profile['contexts'][0]['id'] if profile['context_status'] == 'known' else None
        for k in COMPONENTS:
            part = values[k]; numerator = part['planned_hours'] if k == 'L' else part['numerator']
            denominator = part['capacity_hours'] if k == 'L' else part['denominator']
            if context_id is not None:
                pending[k] = [d for d in pending[k] if d['context_id'] == context_id]
            decisions = pending[k] if not reasons[k] else []
            if decisions and states[k].baseline is None:
                raise ValueError(f'Для {k} оберіть попередні придатні періоди до рішення, щоб відновити контрольну базу')
            if decisions: pending[k] = []
            state, result = update(states[k], component=k, start=start, end=end, period_id=p['id'],
                numerator=numerator, denominator=denominator, context_status=profile['context_status'] if profile['context_status'] in ('known','mixed') else 'unknown',
                context_id=context_id, eligible=not reasons[k], reason='; '.join(reasons[k]) or None,
                params=Parameters(**snapshot['parameters'][k]), decisions=decisions)
            states[k] = state
            result.update({'period': p, 'component': k, 'context_id': context_id, 'numerator': numerator,
                           'denominator': denominator, 'reasons': reasons[k], 'applied_events': decisions})
            rows.append(result)
    return rows


def run_data(db, run):
    rows = db.scalars(select(AdaptiveResult).where(AdaptiveResult.run_id == run.id).order_by(AdaptiveResult.id)).all()
    candidates = {c.result_id: candidate_data(c) for c in db.scalars(select(AdaptiveCandidate).where(AdaptiveCandidate.run_id == run.id))}
    results = []
    for row in rows:
        value = json.loads(row.result); value['candidate_record'] = candidates.get(row.id); results.append(value)
    return {'id': run.id, 'algorithm': run.algorithm, 'calculated_at': iso(run.calculated_at),
            'input_hash': run.input_hash, 'snapshot': json.loads(run.snapshot), 'results': results}

@router.get('/runs')
def runs(project_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id)
    return [run_data(db, r) for r in db.scalars(select(AdaptiveRun).where(AdaptiveRun.project_id == project_id).order_by(AdaptiveRun.id.desc()))]

@router.post('/runs', status_code=201)
def create_run(project_id: int, data: RunInput, db: Session = Depends(get_db)):
    if set(data.parameters) != set(COMPONENTS) or len(data.period_ids) != len(set(data.period_ids)):
        raise HTTPException(422, 'Потрібні параметри всіх компонентів і різні періоди')
    try: params = {k: asdict(Parameters(**v.model_dump())) for k,v in data.parameters.items()}
    except ValueError as e: raise HTTPException(422, str(e))
    lock(db); project_exists(db, project_id); at = now()
    periods = db.scalars(select(AnalysisPeriod).where(AnalysisPeriod.project_id == project_id, AnalysisPeriod.id.in_(data.period_ids)).order_by(AnalysisPeriod.start_date, AnalysisPeriod.id)).all()
    if len(periods) != len(data.period_ids): raise HTTPException(404, 'Період не знайдено в проєкті')
    if any(not p.closed_at or utc(p.closed_at) > utc(at) or boundary(p.end_date + timedelta(days=1)) > utc(at) for p in periods):
        raise HTTPException(422, 'Виберіть лише завершені й закриті періоди')
    profiles = []
    task_created = {str(t.id): iso(t.created_at) for t in db.scalars(select(Task).where(Task.project_id == project_id))}
    for p in periods:
        profile = prepare_profile(project_id, p.id, db, at); profile['period']['closed'] = True; profile['task_created'] = task_created; profiles.append(profile)
    coverage = {c.component: iso(c.started_at) for c in db.scalars(select(AdaptiveCoverage))}
    decisions = [decision_data(db, d) for d in db.scalars(select(AdaptiveDecision).where(AdaptiveDecision.project_id == project_id).order_by(AdaptiveDecision.created_at, AdaptiveDecision.id))]
    snapshot = {'algorithm': METHOD, 'calculated_at': iso(at), 'parameters': params, 'coverage': coverage,
                'profiles': profiles, 'decisions': decisions}
    serialized = canonical(snapshot); snapshot = json.loads(serialized)
    digest = hashlib.sha256(serialized.encode('utf-8')).hexdigest()
    existing = db.scalar(select(AdaptiveRun).where(AdaptiveRun.project_id == project_id, AdaptiveRun.input_hash == digest))
    if existing: return run_data(db, existing)
    try:
        output = replay(snapshot)
    except ValueError as e:
        raise HTTPException(422, str(e))
    run = AdaptiveRun(project_id=project_id, algorithm=METHOD, input_hash=digest, calculated_at=at, snapshot=serialized)
    db.add(run); db.flush()
    profile_by_id = {p['period']['id']: p for p in profiles}
    for result in output:
        row = AdaptiveResult(run_id=run.id, period_id=result['period']['id'], component=result['component'], result=canonical(result)); db.add(row); db.flush()
        if result['candidate']:
            candidate = result['candidate']; evidence = dict(candidate)
            evidence['observations'] = [profile_by_id[e['period_id']] for e in candidate['periods']]
            db.add(AdaptiveCandidate(project_id=project_id, run_id=run.id, result_id=row.id, component=result['component'], context_id=candidate['context_id'], evidence=canonical(evidence), formed_at=at))
    db.commit(); return run_data(db, run)

@router.get('/decisions')
def decisions(project_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id)
    return [decision_data(db, d) for d in db.scalars(select(AdaptiveDecision).where(AdaptiveDecision.project_id == project_id).order_by(AdaptiveDecision.created_at.desc(), AdaptiveDecision.id.desc()))]

@router.post('/decisions', status_code=201)
def decide(project_id: int, data: DecisionInput, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id)
    old = db.scalar(select(AdaptiveDecision).where(AdaptiveDecision.project_id == project_id, AdaptiveDecision.idempotency_key == data.idempotency_key))
    if old:
        if (old.candidate_id, old.decision, old.author, old.justification) != (data.candidate_id, data.decision, data.author, data.justification) or db.get(AdaptiveCandidate, old.candidate_id).component != data.component:
            raise HTTPException(409, 'Ключ уже використано з іншим змістом')
        return decision_data(db, old)
    c = db.get(AdaptiveCandidate, data.candidate_id)
    if not c or c.project_id != project_id or c.component != data.component: raise HTTPException(404, 'Кандидата компонента не знайдено')
    if db.scalar(select(AdaptiveDecision).where(AdaptiveDecision.candidate_id == c.id)):
        raise HTTPException(409, 'Для кандидата вже записано рішення')
    evidence = json.loads(c.evidence)
    period_ids = [p['period_id'] for p in evidence['periods']]
    previous = db.scalars(select(AdaptiveCandidate).join(AdaptiveDecision, AdaptiveDecision.candidate_id == AdaptiveCandidate.id).where(
        AdaptiveCandidate.project_id == project_id, AdaptiveCandidate.component == c.component, AdaptiveCandidate.context_id == c.context_id)).all()
    if any([p['period_id'] for p in json.loads(item.evidence)['periods']] == period_ids for item in previous):
        raise HTTPException(409, 'Для цього складу кандидата вже записано рішення')
    current = db.scalar(select(ContextVersion).where(ContextVersion.project_id == project_id, ContextVersion.effective_at <= now()).order_by(ContextVersion.effective_at.desc(), ContextVersion.version.desc()))
    if not current or current.id != c.context_id: raise HTTPException(409, 'Контекст кандидата вже не актуальний')
    obj = AdaptiveDecision(project_id=project_id, candidate_id=c.id, decision=data.decision, author=data.author,
                           justification=data.justification, idempotency_key=data.idempotency_key, created_at=now())
    db.add(obj); db.commit(); db.refresh(obj); return decision_data(db, obj)
