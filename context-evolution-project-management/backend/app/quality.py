"""Review lifecycle and reproducible first-decision analytics."""
import json
from datetime import timedelta
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session
from .db import get_db
from .analytics import boundary, utc, iso, lock, project_exists
from .models import AnalysisPeriod, ContextVersion, Task, ReviewCycle, ReviewDecision, QualityRun, now
from .team_behavior_core import quality

router = APIRouter(prefix='/api/projects/{project_id}/quality')

class Submission(BaseModel):
    author: str = Field(min_length=1, max_length=200)
    comment: str = Field(default='', max_length=5000)
    idempotency_key: str = Field(min_length=1, max_length=100)
    @field_validator('author', 'comment', 'idempotency_key', mode='before')
    @classmethod
    def trim(cls, value): return value.strip() if isinstance(value, str) else value

class Decision(Submission):
    outcome: Literal['accepted', 'returned']
    reason: str = Field(default='', max_length=5000)
    @field_validator('reason', mode='before')
    @classmethod
    def trim_reason(cls, value): return value.strip() if isinstance(value, str) else value


def context_id(db, project_id):
    c = db.scalar(select(ContextVersion).where(ContextVersion.project_id == project_id).order_by(ContextVersion.version.desc()))
    return c.id if c else None

def task_in_project(db, project_id, task_id):
    task = db.get(Task, task_id)
    if not task or task.project_id != project_id: raise HTTPException(404, 'Завдання не знайдено в проєкті')
    return task

def decision_data(d):
    return {'id': d.id, 'cycle_id': d.cycle_id, 'outcome': d.outcome, 'author': d.author, 'comment': d.comment,
            'reason': d.reason, 'context_id': d.context_id, 'decided_at': iso(d.decided_at)}

def cycle_data(c, d=None):
    return {'id': c.id, 'task_id': c.task_id, 'author': c.author, 'comment': c.comment, 'context_id': c.context_id,
            'submitted_at': iso(c.submitted_at), 'decision': decision_data(d) if d else None}

def run_data(r):
    return {'id': r.id, 'period_id': r.period_id, 'calculated_at': iso(r.calculated_at), 'methodology': r.methodology,
            'snapshot': json.loads(r.snapshot), 'result': json.loads(r.result)}

@router.get('/tasks/{task_id}/cycles')
def history(project_id: int, task_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id); task_in_project(db, project_id, task_id)
    cycles = db.scalars(select(ReviewCycle).where(ReviewCycle.project_id == project_id, ReviewCycle.task_id == task_id).order_by(ReviewCycle.id)).all()
    decisions = {d.cycle_id: d for d in db.scalars(select(ReviewDecision).where(ReviewDecision.project_id == project_id))}
    return [cycle_data(c, decisions.get(c.id)) for c in cycles]

@router.post('/tasks/{task_id}/cycles', status_code=201)
def submit(project_id: int, task_id: int, data: Submission, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id); task_in_project(db, project_id, task_id)
    prior = db.scalar(select(ReviewCycle).where(ReviewCycle.project_id == project_id, ReviewCycle.idempotency_key == data.idempotency_key))
    if prior:
        if (prior.task_id, prior.author, prior.comment) != (task_id, data.author, data.comment): raise HTTPException(409, 'Ключ уже використано з іншим змістом')
        return cycle_data(prior, db.scalar(select(ReviewDecision).where(ReviewDecision.cycle_id == prior.id)))
    last = db.scalar(select(ReviewCycle).where(ReviewCycle.task_id == task_id).order_by(ReviewCycle.id.desc()))
    if last:
        decision = db.scalar(select(ReviewDecision).where(ReviewDecision.cycle_id == last.id))
        if not decision: raise HTTPException(409, 'Результат уже очікує перевірки')
        if decision.outcome != 'returned': raise HTTPException(409, 'Результат уже прийнято')
    cycle = ReviewCycle(project_id=project_id, task_id=task_id, author=data.author, comment=data.comment,
                        context_id=context_id(db, project_id), submitted_at=now(), idempotency_key=data.idempotency_key)
    db.add(cycle); db.commit(); db.refresh(cycle)
    return cycle_data(cycle)

@router.post('/cycles/{cycle_id}/decision', status_code=201)
def decide(project_id: int, cycle_id: int, data: Decision, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id)
    cycle = db.get(ReviewCycle, cycle_id)
    if not cycle or cycle.project_id != project_id: raise HTTPException(404, 'Цикл не знайдено в проєкті')
    prior = db.scalar(select(ReviewDecision).where(ReviewDecision.project_id == project_id, ReviewDecision.idempotency_key == data.idempotency_key))
    if prior:
        if (prior.cycle_id, prior.outcome, prior.author, prior.comment, prior.reason) != (cycle_id, data.outcome, data.author, data.comment, data.reason): raise HTTPException(409, 'Ключ уже використано з іншим змістом')
        return decision_data(prior)
    if data.outcome == 'returned' and not data.reason: raise HTTPException(422, 'Укажіть причину повернення')
    if cycle.decided_at is not None or db.scalar(select(ReviewDecision).where(ReviewDecision.cycle_id == cycle_id)):
        raise HTTPException(409, 'Цикл уже завершено')
    at = now()
    decision = ReviewDecision(project_id=project_id, cycle_id=cycle_id, outcome=data.outcome, author=data.author,
                              comment=data.comment, reason=data.reason, context_id=context_id(db, project_id), decided_at=at, idempotency_key=data.idempotency_key)
    cycle.decided_at = at
    db.add(decision); db.commit(); db.refresh(decision)
    return decision_data(decision)

@router.get('/runs')
def runs(project_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id)
    return [run_data(r) for r in db.scalars(select(QualityRun).where(QualityRun.project_id == project_id).order_by(QualityRun.id.desc()))]

def prepare_quality(project_id: int, period_id: int, db: Session, calculated):
    period = db.get(AnalysisPeriod, period_id)
    if not period or period.project_id != project_id: raise HTTPException(404, 'Період не знайдено')
    at = calculated; start = boundary(period.start_date); end = boundary(period.end_date + timedelta(days=1)); cutoff = min(at, end)
    cycles = [c for c in db.scalars(select(ReviewCycle).where(ReviewCycle.project_id == project_id).order_by(ReviewCycle.id)) if utc(c.submitted_at) < cutoff]
    cycle_ids = {c.id for c in cycles}
    decisions = [d for d in db.scalars(select(ReviewDecision).where(ReviewDecision.project_id == project_id).order_by(ReviewDecision.decided_at, ReviewDecision.id)) if d.cycle_id in cycle_ids and utc(d.decided_at) < cutoff]
    by_cycle = {d.cycle_id: d for d in decisions}
    task_by_cycle = {c.id: c.task_id for c in cycles}
    tasks = {t.id: t.name for t in db.scalars(select(Task).where(Task.project_id == project_id))}
    first = {}
    for d in decisions: first.setdefault(task_by_cycle[d.cycle_id], d)
    selected = [(tid, d) for tid, d in first.items() if start <= utc(d.decided_at) < cutoff]
    pending = [c for c in cycles if c.id not in by_cycle]
    aggregate = quality([(task_by_cycle[d.cycle_id], utc(d.decided_at), d.outcome == 'accepted') for d in decisions], start, cutoff)
    aggregate.update({'period': {'id': period.id, 'name': period.name, 'start_date': period.start_date.isoformat(), 'end_date': period.end_date.isoformat()},
                      'cutoff': iso(cutoff), 'preliminary': at < end,
                      'first_decisions': [{'task_id': tid, 'task_name': tasks.get(tid, ''), **decision_data(d)} for tid, d in selected],
                      'pending': [{'task_id': c.task_id, 'task_name': tasks.get(c.task_id, ''), 'cycle_id': c.id, 'submitted_at': iso(c.submitted_at)} for c in pending]})
    snapshot = {'timezone': 'Europe/Kyiv', 'cutoff': iso(cutoff), 'parameters': {'interval': '[start, cutoff)', 'pending': 'open at cutoff; all project history'},
                'cycles': [cycle_data(c, by_cycle.get(c.id)) for c in cycles], 'task_names': tasks}
    return aggregate, snapshot

@router.post('/runs/{period_id}', status_code=201)
def calculate(project_id: int, period_id: int, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id)
    calculated = now()
    result, snapshot = prepare_quality(project_id, period_id, db, calculated)
    run = QualityRun(project_id=project_id, period_id=period_id, calculated_at=calculated, methodology='first-review-v1', snapshot=json.dumps(snapshot, ensure_ascii=False), result=json.dumps(result, ensure_ascii=False))
    db.add(run); db.commit(); db.refresh(run)
    return run_data(run)
