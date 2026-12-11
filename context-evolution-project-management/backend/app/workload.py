"""Append-only workload records and immutable period snapshots."""
import json
from datetime import timedelta
from math import isfinite
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session
from .db import get_db
from .analytics import boundary, utc, iso, lock, project_exists
from .models import AnalysisPeriod, ContextVersion, Participation, Task, WorkloadEntry, WorkloadRun, now
from .team_behavior_core import workload

router = APIRouter(prefix='/api/projects/{project_id}/workload')

class EntryIn(BaseModel):
    kind: Literal['estimate', 'plan', 'capacity', 'no_plan']
    task_id: int | None = None
    participation_id: int | None = None
    period_id: int | None = None
    hours: float = Field(ge=0, allow_inf_nan=False)
    author: str = Field(min_length=1, max_length=200)

    @field_validator('author', mode='before')
    @classmethod
    def strip_author(cls, v):
        return v.strip() if isinstance(v, str) else v


def entry_data(e):
    return {'id': e.id, 'kind': e.kind, 'task_id': e.task_id, 'participation_id': e.participation_id,
            'period_id': e.period_id, 'hours': e.hours, 'author': e.author, 'context_id': e.context_id,
            'created_at': iso(e.created_at)}


def run_data(r):
    return {'id': r.id, 'period_id': r.period_id, 'calculated_at': iso(r.calculated_at),
            'methodology': r.methodology, 'snapshot': json.loads(r.snapshot), 'result': json.loads(r.result)}

@router.get('/entries')
def entries(project_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id)
    return [entry_data(e) for e in db.scalars(select(WorkloadEntry).where(WorkloadEntry.project_id == project_id).order_by(WorkloadEntry.id.desc()))]

@router.post('/entries', status_code=201)
def create_entry(project_id: int, data: EntryIn, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id)
    required = {'estimate': (True, False, False), 'plan': (True, True, True), 'capacity': (False, True, True), 'no_plan': (False, True, True)}[data.kind]
    if tuple(x is not None for x in (data.task_id, data.participation_id, data.period_id)) != required:
        raise HTTPException(422, 'Некоректні поля для типу запису')
    if data.kind == 'no_plan' and data.hours != 0:
        raise HTTPException(422, '????????????? ??????????? ?????? ??? ??????? ???? ?????')
    for cls, key in ((Task, data.task_id), (Participation, data.participation_id), (AnalysisPeriod, data.period_id)):
        if key is not None:
            obj = db.get(cls, key)
            if obj is None or obj.project_id != project_id:
                raise HTTPException(404, 'Пов’язаний запис не знайдено в цьому проєкті')
    if data.participation_id:
        p = db.get(Participation, data.participation_id)
        period = db.get(AnalysisPeriod, data.period_id)
        if utc(p.started_at) >= boundary(period.end_date + timedelta(days=1)) or (p.ended_at and utc(p.ended_at) <= boundary(period.start_date)):
            raise HTTPException(422, 'Участь не перетинається з періодом')
    context = db.scalar(select(ContextVersion).where(ContextVersion.project_id == project_id).order_by(ContextVersion.version.desc()))
    e = WorkloadEntry(project_id=project_id, context_id=context.id if context else None, created_at=now(), **data.model_dump())
    db.add(e); db.commit(); db.refresh(e)
    return entry_data(e)

@router.get('/runs')
def runs(project_id: int, db: Session = Depends(get_db)):
    project_exists(db, project_id)
    return [run_data(r) for r in db.scalars(select(WorkloadRun).where(WorkloadRun.project_id == project_id).order_by(WorkloadRun.id.desc()))]

def prepare_workload(project_id: int, period_id: int, db: Session, calculated):
    period = db.get(AnalysisPeriod, period_id)
    if not period or period.project_id != project_id: raise HTTPException(404, 'Період не знайдено')
    start, end = boundary(period.start_date), boundary(period.end_date + timedelta(days=1))
    cutoff = min(calculated, end)
    ps = db.scalars(select(Participation).where(Participation.project_id == project_id)).all()
    ps = [p for p in ps if utc(p.started_at) < min(end, calculated) and (p.ended_at is None or utc(p.ended_at) > start)]
    records = db.scalars(select(WorkloadEntry).where(WorkloadEntry.project_id == project_id, WorkloadEntry.period_id == period_id).order_by(WorkloadEntry.id)).all()
    records = [e for e in records if utc(e.created_at) < cutoff]
    # A role change creates a new Participation, but must not count a person twice.
    member_by_participation = {p.id: p.member_id for p in ps}
    latest = {}
    for e in records:
        member_id = member_by_participation.get(e.participation_id)
        if member_id is not None:
            latest[(e.kind, member_id, e.task_id)] = e
    people = {p.member_id: p for p in ps}
    rows = []
    for member_id, p in people.items():
        cap = latest.get(('capacity', member_id, None))
        reset = latest.get(('no_plan', member_id, None))
        plans = [e for (kind, mid, _), e in latest.items() if kind == 'plan' and mid == member_id and (reset is None or e.id > reset.id)]
        rows.append({'member_id': member_id, 'participation_id': p.id, 'name': p.member.name,
                     'planned_hours': sum(e.hours for e in plans) if plans else (0.0 if reset else None),
                     'capacity_hours': cap.hours if cap else None})
    result = workload(rows)
    result['covered'] = sum(row['state'] != 'no_data' for row in result['members'])
    result['total_members'] = len(rows)
    result['period'] = {'id': period.id, 'name': period.name, 'start_date': period.start_date.isoformat(), 'end_date': period.end_date.isoformat()}
    result['preliminary'] = calculated < end
    result['cutoff'] = iso(cutoff)
    snapshot = {'timezone': 'Europe/Kyiv', 'cutoff': iso(cutoff), 'entries': [entry_data(e) for e in records], 'members': rows,
                'parameters': {'interval': '[start, end)', 'unknown_plan': 'no_data'}}
    return result, snapshot

@router.post('/runs/{period_id}', status_code=201)
def create_run(project_id: int, period_id: int, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id)
    calculated = now()
    result, snapshot = prepare_workload(project_id, period_id, db, calculated)
    run = WorkloadRun(project_id=project_id, period_id=period_id, calculated_at=calculated, methodology='planned-workload-v1', snapshot=json.dumps(snapshot, ensure_ascii=False), result=json.dumps(result, ensure_ascii=False))
    db.add(run); db.commit(); db.refresh(run)
    return run_data(run)
