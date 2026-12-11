"""Prepare reproducible historical observations and expose analysis endpoints."""
import hashlib
import json
from dataclasses import asdict
from typing import Literal
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from .analytics_core import Parameters, State, update
from .controlled_core import ControlledState, update_controlled
from .db import get_db
from .models import AnalysisPeriod, AnalysisResult, AnalysisRun, BaselineCandidate, BaselineDecision, ContextVersion, Project, Task, now
from .recommendations import generate_for_run

router = APIRouter(prefix='/api')
KYIV = ZoneInfo('Europe/Kyiv')
ALGORITHM = 'timeliness-ewma-v1'
CONTROLLED = 'controlled_context_ewma_v2'
VALID_STATUS = {'todo', 'in_progress', 'blocked', 'done'}


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def boundary(day):
    return datetime.combine(day, time.min, KYIV).astimezone(timezone.utc)


def iso(value):
    return utc(value).isoformat().replace('+00:00', 'Z')


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def project_exists(db, project_id):
    if not db.get(Project, project_id):
        raise HTTPException(404, 'Проєкт не знайдено')


def lock(db):
    if db.bind.dialect.name == 'sqlite':
        db.execute(text('BEGIN IMMEDIATE'))


class PeriodIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    start_date: date
    end_date: date

    @field_validator('name', mode='before')
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value


class RunIn(BaseModel):
    method: Literal['context_ewma_v1', 'controlled_context_ewma_v2'] = 'context_ewma_v1'
    alpha: float = 0.2
    delta: float = 0.15
    k: int = Field(default=2, strict=True)
    n_min: int = Field(default=5, strict=True)


class BaselineDecisionIn(BaseModel):
    candidate_id: int
    decision: Literal['accept', 'keep']
    author: str = Field(min_length=1, max_length=200)
    justification: str = Field(min_length=1, max_length=5000)
    idempotency_key: str = Field(min_length=1, max_length=100)

    @field_validator('author', 'justification', 'idempotency_key', mode='before')
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value


def period_data(p):
    return {'id': p.id, 'name': p.name, 'start_date': p.start_date.isoformat(),
            'end_date': p.end_date.isoformat(), 'status': 'closed' if p.closed_at else 'open',
            'closed_at': iso(p.closed_at) if p.closed_at else None}


@router.get('/projects/{project_id}/periods')
def periods(project_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id)
    return [period_data(p) for p in db.scalars(select(AnalysisPeriod).where(AnalysisPeriod.project_id == project_id).order_by(AnalysisPeriod.start_date, AnalysisPeriod.id))]


@router.post('/projects/{project_id}/periods', status_code=201)
def create_period(project_id: int, data: PeriodIn, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id)
    if data.end_date < data.start_date:
        raise HTTPException(422, 'Кінець періоду не може передувати початку')
    if db.scalar(select(AnalysisPeriod).where(AnalysisPeriod.project_id == project_id, AnalysisPeriod.start_date <= data.end_date, AnalysisPeriod.end_date >= data.start_date)):
        raise HTTPException(409, 'Періоди одного проєкту не можуть перетинатися')
    p = AnalysisPeriod(project_id=project_id, **data.model_dump())
    db.add(p); db.commit(); db.refresh(p)
    return period_data(p)


@router.post('/periods/{period_id}/close')
def close_period(period_id: int, db: Session = Depends(get_db)):
    lock(db); p = db.get(AnalysisPeriod, period_id)
    if not p: raise HTTPException(404, 'Період не знайдено')
    if utc(now()) < boundary(p.end_date + timedelta(days=1)):
        raise HTTPException(422, 'Період можна закрити лише після завершення його останнього дня за часом Києва')
    if not p.closed_at:
        p.closed_at = now(); db.commit(); db.refresh(p)
    return period_data(p)


def make_snapshot(db, project_id, params):
    periods = db.scalars(select(AnalysisPeriod).where(AnalysisPeriod.project_id == project_id, AnalysisPeriod.closed_at != None).order_by(AnalysisPeriod.start_date, AnalysisPeriod.id)).all()
    contexts = db.scalars(select(ContextVersion).where(ContextVersion.project_id == project_id).order_by(ContextVersion.effective_at, ContextVersion.version)).all()
    tasks = db.scalars(select(Task).where(Task.project_id == project_id).options(selectinload(Task.events)).order_by(Task.id)).all()
    obs = []
    for p in periods:
        start, end = boundary(p.start_date), boundary(p.end_date + timedelta(days=1))
        prior = [c for c in contexts if utc(c.effective_at) <= start]
        inside = [c for c in contexts if start < utc(c.effective_at) < end]
        context_status = 'unknown' if not prior else ('mixed' if inside else 'known')
        # An unknown beginning remains unknown even if a context is introduced later.
        relevant = ([prior[-1]] if prior else []) + inside
        context_snapshot = [{'id': c.id, 'version': c.version, 'effective_at': iso(c.effective_at), 'stage': c.stage, 'conditions': c.conditions, 'reason': c.reason, 'team': json.loads(c.team_snapshot)} for c in relevant]
        details = []
        for task in tasks:
            if not p.start_date <= task.initial_due_date <= p.end_date: continue
            deadline = boundary(task.initial_due_date + timedelta(days=1))
            evs = sorted((e for e in task.events if e.field == 'status' and utc(e.occurred_at) < deadline), key=lambda e: (utc(e.occurred_at), e.id))
            history = [{'id': e.id, 'occurred_at': iso(e.occurred_at), 'old_value': e.old_value, 'new_value': e.new_value} for e in evs]
            reason = None
            if utc(task.created_at) >= deadline:
                reason = 'Створено після початкового строку'
            elif not evs or evs[0].old_value is not None or any(e.new_value not in VALID_STATUS for e in evs):
                reason = 'Неможливо відновити початковий статус'
            elif any(utc(e.occurred_at) < utc(task.created_at) for e in evs) or any(evs[i].old_value != evs[i-1].new_value for i in range(1, len(evs))):
                reason = 'Непослідовна історія статусів'
            on_time = None if reason else evs[-1].new_value == 'done'
            deadline_context = [c for c in contexts if utc(c.effective_at) < deadline]
            details.append({'id': task.id, 'name': task.name, 'initial_due_date': task.initial_due_date.isoformat(), 'created_at': iso(task.created_at), 'deadline_utc': iso(deadline), 'history': history, 'eligible': not reason, 'on_time': on_time, 'exclusion_reason': reason, 'context_version': deadline_context[-1].version if deadline_context else None, 'context_id': deadline_context[-1].id if deadline_context else None})
        obs.append({'period': period_data(p), 'context_status': context_status, 'context_id': prior[-1].id if context_status == 'known' else None, 'contexts': context_snapshot, 'tasks': details})
    return {'algorithm': ALGORITHM, 'timezone': 'Europe/Kyiv', 'parameters': asdict(params), 'observations': obs}


def candidate_data(candidate):
    return {'id': candidate.id, 'project_id': candidate.project_id, 'run_id': candidate.run_id,
            'result_id': candidate.result_id, 'context_id': candidate.context_id,
            'numerator': candidate.numerator, 'denominator': candidate.denominator,
            'value': candidate.value, 'evidence': json.loads(candidate.evidence),
            'formed_at': iso(candidate.formed_at)}


def baseline_decision_data(db, decision):
    return {'id': decision.id, 'candidate_id': decision.candidate_id,
            'decision': decision.decision, 'author': decision.author,
            'justification': decision.justification, 'idempotency_key': decision.idempotency_key,
            'created_at': iso(decision.created_at),
            'context_id': db.get(BaselineCandidate, decision.candidate_id).context_id,
            'candidate': candidate_data(db.get(BaselineCandidate, decision.candidate_id))}


@router.get('/projects/{project_id}/baseline/candidates')
def baseline_candidates(project_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id)
    return [candidate_data(c) for c in db.scalars(select(BaselineCandidate).where(BaselineCandidate.project_id == project_id).order_by(BaselineCandidate.id.desc()))]


@router.get('/projects/{project_id}/baseline/decisions')
def baseline_decisions(project_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id)
    return [baseline_decision_data(db, d) for d in db.scalars(select(BaselineDecision).where(BaselineDecision.project_id == project_id).order_by(BaselineDecision.created_at, BaselineDecision.id))]


@router.post('/projects/{project_id}/baseline/decisions')
def create_baseline_decision(project_id: int, data: BaselineDecisionIn, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id)
    prior = db.scalar(select(BaselineDecision).where(BaselineDecision.project_id == project_id, BaselineDecision.idempotency_key == data.idempotency_key))
    if prior:
        if (prior.candidate_id, prior.decision, prior.author, prior.justification) != (data.candidate_id, data.decision, data.author, data.justification):
            raise HTTPException(409, 'Ключ ідемпотентності вже використано з іншим змістом')
        return baseline_decision_data(db, prior)
    candidate = db.get(BaselineCandidate, data.candidate_id)
    if not candidate or candidate.project_id != project_id:
        raise HTTPException(404, 'Кандидата не знайдено')
    current = db.scalar(select(ContextVersion).where(ContextVersion.project_id == project_id, ContextVersion.effective_at <= now()).order_by(ContextVersion.effective_at.desc(), ContextVersion.version.desc()))
    if not current or current.id != candidate.context_id:
        raise HTTPException(409, 'Контекст кандидата вже не є поточним')
    decision = BaselineDecision(project_id=project_id, created_at=now(), **data.model_dump())
    db.add(decision); db.commit(); db.refresh(decision)
    return baseline_decision_data(db, decision)


def replay_controlled(snapshot):
    """Reproduce calculations using only serialized observations and events."""
    params = Parameters(**snapshot['parameters'])
    state = ControlledState(); output = []; pending = []
    events = iter(snapshot['baseline_decisions']); next_event = next(events, None)
    current_observations = {o['period']['id']: o for o in snapshot['observations']}
    for observation in snapshot['observations']:
        p = observation['period']; tasks = observation['tasks']
        eligible = sum(t['eligible'] for t in tasks); on_time = sum(t['on_time'] is True for t in tasks)
        start = date.fromisoformat(p['start_date'])
        while next_event and datetime.fromisoformat(next_event['created_at'].replace('Z', '+00:00')) <= boundary(start):
            pending.append(next_event); next_event = next(events, None)
        applicable = []
        if observation['context_status'] == 'known':
            context_id = observation['context_id']
            # Events from an obsolete context cannot affect a later context.
            pending = [e for e in pending if e['context_id'] == context_id]
            if eligible >= params.n_min:
                applicable, pending = pending, []
        state, result = update_controlled(state, start=start, end=date.fromisoformat(p['end_date']), period_id=p['id'], eligible=eligible, on_time=on_time, context_status=observation['context_status'], context_id=observation['context_id'], params=params, decisions=applicable)
        used = [e for e in applicable if e['id'] in result['applied_decisions']]
        result['decision_evidence_changed'] = any(any(current_observations.get(o['period']['id']) != o for o in e['candidate']['evidence']['observations']) for e in used)
        result.update({'period': p, 'context_id': observation['context_id'], 'context_status': observation['context_status'], 'contexts': observation['contexts'], 'n_eligible': eligible, 'n_on_time': on_time, 'n_excluded': len(tasks)-eligible, 'tasks': tasks})
        output.append(result)
    return output


def run_data(db, run, include_results=True):
    result = {'id': run.id, 'algorithm': run.algorithm, 'parameters': json.loads(run.parameters), 'input_hash': run.input_hash, 'calculated_at': iso(run.calculated_at)}
    if include_results:
        result['results'] = [dict(id=r.id, previous_id=r.previous_id, **json.loads(r.result_json)) for r in db.scalars(select(AnalysisResult).where(AnalysisResult.run_id == run.id).order_by(AnalysisResult.id))]
        result['input_snapshot'] = json.loads(run.input_snapshot)
    return result


@router.get('/projects/{project_id}/analysis/runs')
def runs(project_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id)
    return [run_data(db, r, False) for r in db.scalars(select(AnalysisRun).where(AnalysisRun.project_id == project_id).order_by(AnalysisRun.id.desc()))]


@router.get('/projects/{project_id}/analysis/runs/{run_id}')
def get_run(project_id: int, run_id: int, db: Session = Depends(get_db)):
    run = db.get(AnalysisRun, run_id)
    if not run or run.project_id != project_id: raise HTTPException(404, 'Запуск аналізу не знайдено')
    return run_data(db, run)


@router.post('/projects/{project_id}/analysis/runs')
def calculate(project_id: int, data: RunIn, db: Session = Depends(get_db)):
    try: params = Parameters(**data.model_dump(exclude={'method'}))
    except ValueError as e: raise HTTPException(422, str(e))
    lock(db); project_exists(db, project_id)
    snapshot = make_snapshot(db, project_id, params)
    if not snapshot['observations']: raise HTTPException(422, 'Немає закритих періодів для аналізу')
    if data.method == CONTROLLED:
        snapshot['algorithm'] = CONTROLLED
        snapshot['baseline_decisions'] = [baseline_decision_data(db, d) for d in db.scalars(select(BaselineDecision).where(BaselineDecision.project_id == project_id).order_by(BaselineDecision.created_at, BaselineDecision.id))]
    serialized = canonical(snapshot)
    digest = hashlib.sha256(serialized.encode('utf-8')).hexdigest()
    existing = db.scalar(select(AnalysisRun).where(AnalysisRun.project_id == project_id, AnalysisRun.input_hash == digest))
    if existing: return run_data(db, existing)
    run = AnalysisRun(project_id=project_id, input_hash=digest, algorithm=snapshot['algorithm'], parameters=canonical(asdict(params)), input_snapshot=serialized)
    db.add(run); db.flush()
    state = State(); previous = None; result_ids = {}; observations_by_id = {o['period']['id']: o for o in snapshot['observations']}
    calculated = replay_controlled(snapshot) if data.method == CONTROLLED else None
    for index, observation in enumerate(snapshot['observations']):
        p = observation['period']; tasks = observation['tasks']
        eligible = sum(1 for t in tasks if t['eligible']); on_time = sum(1 for t in tasks if t['on_time'] is True)
        if calculated is None:
            state, result = update(state, start=date.fromisoformat(p['start_date']), end=date.fromisoformat(p['end_date']), eligible=eligible, on_time=on_time, context_status=observation['context_status'], context_id=observation['context_id'], params=params)
            result.update({'period': p, 'context_id': observation['context_id'], 'context_status': observation['context_status'], 'contexts': observation['contexts'], 'n_eligible': eligible, 'n_on_time': on_time, 'n_excluded': len(tasks)-eligible, 'tasks': tasks})
        else:
            result = calculated[index]
        row = AnalysisResult(run_id=run.id, period_id=p['id'], previous_id=previous, result_json=canonical(result))
        db.add(row); db.flush(); previous = row.id; result_ids[p['id']] = row.id
        if calculated is not None and result['candidate']:
            c = result['candidate']; period_ids = [item['period_id'] for item in c['periods']]
            evidence = {'periods': c['periods'], 'result_ids': [result_ids[i] for i in period_ids], 'observations': [observations_by_id[i] for i in period_ids]}
            candidate = BaselineCandidate(project_id=project_id, run_id=run.id, result_id=row.id, context_id=c['context_id'], numerator=c['numerator'], denominator=c['denominator'], value=c['value'], evidence=canonical(evidence))
            db.add(candidate); db.flush()
            result['candidate'] = candidate_data(candidate); row.result_json = canonical(result)
    db.commit()
    # Recommendations use the committed immutable results, in a separate transaction.
    lock(db); generate_for_run(db, run); db.commit(); db.refresh(run)
    return run_data(db, run)
