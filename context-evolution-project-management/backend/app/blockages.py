"""Independent task blockage lifecycle and reproducible analytics."""
import json
from datetime import timedelta
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field,field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session,selectinload
from .db import get_db
from .analytics import boundary,utc,iso,lock,project_exists
from .quality import context_id,task_in_project
from .models import Blockage,BlockageRun,BlockageObservation,AnalysisPeriod,ContextVersion,Task,now
from .team_behavior_core import blockage_result_from_snapshot

router=APIRouter(prefix='/api/projects/{project_id}/blockages')
class Start(BaseModel):
    task_id:int
    category:Literal['external','approval','resources','technical','requirements','other']
    explanation:str=Field(min_length=1,max_length=5000)
    author:str=Field(min_length=1,max_length=200)
    idempotency_key:str=Field(min_length=1,max_length=100)
    @field_validator('explanation','author','idempotency_key',mode='before')
    @classmethod
    def trim(cls,v):return v.strip() if isinstance(v,str) else v
class End(BaseModel):
    comment:str=Field(default='',max_length=5000)
    author:str=Field(min_length=1,max_length=200)
    idempotency_key:str=Field(min_length=1,max_length=100)
    @field_validator('comment','author','idempotency_key',mode='before')
    @classmethod
    def trim(cls,v):return v.strip() if isinstance(v,str) else v

def data(b,cutoff=None):
    ended=b.ended_at is not None and (cutoff is None or utc(b.ended_at)<cutoff)
    return {'id':b.id,'task_id':b.task_id,'category':b.category,'explanation':b.explanation,'author':b.author,
            'context_id':b.context_id,'started_at':iso(b.started_at),'ended_at':iso(b.ended_at) if ended else None,
            'end_author':b.end_author if ended else None,'end_comment':b.end_comment if ended else None,
            'end_context_id':b.end_context_id if ended else None,'end_system':bool(b.end_system) if ended else False}

def close_on_done(db,task,at,cv):
    b=db.scalar(select(Blockage).where(Blockage.task_id==task.id,Blockage.ended_at==None))
    if b:
        b.ended_at=at;b.end_author='Система';b.end_comment='Автоматичне зняття: завдання завершено';b.end_context_id=cv.id if cv else None;b.end_system=1

@router.get('')
def list_blocks(project_id:int,db:Session=Depends(get_db)):
    project_exists(db,project_id)
    return [data(b) for b in db.scalars(select(Blockage).where(Blockage.project_id==project_id).order_by(Blockage.id.desc()))]

@router.post('',status_code=201)
def start_block(project_id:int,payload:Start,db:Session=Depends(get_db)):
    lock(db);project_exists(db,project_id);t=task_in_project(db,project_id,payload.task_id)
    prior=db.scalar(select(Blockage).where(Blockage.project_id==project_id,Blockage.idempotency_key==payload.idempotency_key))
    if prior:
        if (prior.task_id,prior.category,prior.explanation,prior.author)!=(payload.task_id,payload.category,payload.explanation,payload.author): raise HTTPException(409,'Ключ уже використано з іншим змістом')
        return data(prior)
    if t.status=='done':raise HTTPException(409,'Завершене завдання не можна заблокувати')
    if db.scalar(select(Blockage).where(Blockage.task_id==t.id,Blockage.ended_at==None)):raise HTTPException(409,'Завдання вже має активне блокування')
    b=Blockage(project_id=project_id,context_id=context_id(db,project_id),started_at=now(),end_system=0,**payload.model_dump())
    db.add(b);db.commit();db.refresh(b);return data(b)

@router.post('/{blockage_id}/end',status_code=201)
def end_block(project_id:int,blockage_id:int,payload:End,db:Session=Depends(get_db)):
    lock(db);project_exists(db,project_id);b=db.get(Blockage,blockage_id)
    if not b or b.project_id!=project_id:raise HTTPException(404,'Блокування не знайдено')
    prior=db.scalar(select(Blockage).where(Blockage.project_id==project_id,Blockage.end_key==payload.idempotency_key))
    if prior:
        if (prior.id,prior.end_author,prior.end_comment)!=(blockage_id,payload.author,payload.comment):raise HTTPException(409,'Ключ уже використано з іншим змістом')
        return data(prior)
    if b.ended_at:raise HTTPException(409,'Блокування вже знято')
    b.ended_at=now();b.end_author=payload.author;b.end_comment=payload.comment;b.end_context_id=context_id(db,project_id);b.end_key=payload.idempotency_key;b.end_system=0
    db.commit();db.refresh(b);return data(b)

def run_data(r):return {'id':r.id,'period_id':r.period_id,'calculated_at':iso(r.calculated_at),'methodology':r.methodology,'snapshot':json.loads(r.snapshot),'result':json.loads(r.result)}

@router.get('/analysis/runs')
def runs(project_id:int,db:Session=Depends(get_db)):
    project_exists(db,project_id);return [run_data(r) for r in db.scalars(select(BlockageRun).where(BlockageRun.project_id==project_id).order_by(BlockageRun.id.desc()))]

def prepare_blockages(project_id: int, period_id: int, db: Session, calculated):
    period = db.get(AnalysisPeriod, period_id)
    if not period or period.project_id!=project_id:raise HTTPException(404,'Період не знайдено')
    at=calculated;start=boundary(period.start_date);end=boundary(period.end_date+timedelta(days=1));cutoff=min(at,end)
    observation=db.get(BlockageObservation,1)
    tasks=db.scalars(select(Task).where(Task.project_id==project_id).options(selectinload(Task.events)).order_by(Task.id)).all()
    blocks=db.scalars(select(Blockage).where(Blockage.project_id==project_id).order_by(Blockage.id)).all()
    contexts=db.scalars(select(ContextVersion).where(ContextVersion.project_id==project_id).order_by(ContextVersion.effective_at,ContextVersion.version)).all()
    snapshot={'start':iso(start),'cutoff':iso(cutoff),'timezone':'Europe/Kyiv','observation_start':iso(observation.started_at) if observation else None,
      'parameters':{'interval':'[start, cutoff)','completed_status':'done','unknown_history':'exclude'},
      'tasks':[{'id':t.id,'name':t.name,'created_at':iso(t.created_at),'events':[{'id':e.id,'occurred_at':iso(e.occurred_at),'old_value':e.old_value,'new_value':e.new_value} for e in t.events if e.field=='status' and utc(e.occurred_at)<cutoff]} for t in tasks if utc(t.created_at)<cutoff],
      'blockages':[data(b,cutoff) for b in blocks if utc(b.started_at)<cutoff],
      'contexts':[{'id':c.id,'version':c.version,'effective_at':iso(c.effective_at),'stage':c.stage,'conditions':c.conditions,'reason':c.reason,'team':json.loads(c.team_snapshot)} for c in contexts if utc(c.effective_at)<cutoff]}
    snapshot.update({'period':{'id':period.id,'name':period.name,'start_date':str(period.start_date),'end_date':str(period.end_date)},
                     'preliminary':at<end,'coverage':'unknown' if observation is None else ('partial' if start<utc(observation.started_at) else 'complete')})
    result=blockage_result_from_snapshot(snapshot)
    return result, snapshot

@router.post('/analysis/runs/{period_id}',status_code=201)
def calculate(project_id: int, period_id: int, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id)
    calculated = now()
    result, snapshot = prepare_blockages(project_id, period_id, db, calculated)
    run = BlockageRun(project_id=project_id, period_id=period_id, calculated_at=calculated, methodology='blockage-task-hours-v1', snapshot=json.dumps(snapshot, ensure_ascii=False), result=json.dumps(result, ensure_ascii=False))
    db.add(run); db.commit(); db.refresh(run)
    return run_data(run)
