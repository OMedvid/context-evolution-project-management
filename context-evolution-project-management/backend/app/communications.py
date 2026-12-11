"""Project-scoped work requests and saved response analytics."""
import json
from datetime import datetime, timedelta, timezone
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session
from .db import get_db
from .analytics import boundary, utc, iso, lock, project_exists
from .quality import context_id
from .models import AnalysisPeriod, ContextVersion, Participation, Task, WorkRequest, WorkRequestEvent, CommunicationRun, now
from .team_behavior_core import communications

router = APIRouter(prefix='/api/projects/{project_id}/requests')

class Create(BaseModel):
    task_id: int | None = None
    author_participation_id: int
    recipient_participation_id: int
    kind: Literal['clarification','approval','help','dependency']
    subject: str = Field(min_length=1,max_length=200)
    body: str = Field(min_length=1,max_length=5000)
    deadline: datetime
    author: str = Field(min_length=1,max_length=200)
    idempotency_key: str = Field(min_length=1,max_length=100)
    @field_validator('subject','body','author','idempotency_key',mode='before')
    @classmethod
    def trim(cls,v): return v.strip() if isinstance(v,str) else v
    @field_validator('deadline')
    @classmethod
    def tz_required(cls,v):
        if v.tzinfo is None or v.utcoffset() is None: raise ValueError('Потрібен часовий пояс строку')
        return v.astimezone(timezone.utc)

class Action(BaseModel):
    kind: Literal['reply','close','cancel']
    body: str = Field(default='',max_length=5000)
    author: str = Field(min_length=1,max_length=200)
    idempotency_key: str = Field(min_length=1,max_length=100)
    @field_validator('body','author','idempotency_key',mode='before')
    @classmethod
    def trim(cls,v): return v.strip() if isinstance(v,str) else v

def ev_data(e):
    return {'id':e.id,'kind':e.kind,'body':e.body,'author':e.author,'context_id':e.context_id,'occurred_at':iso(e.occurred_at)}

def req_data(db,r,events,cutoff=None):
    recipient=db.get(Participation,r.recipient_participation_id); author=db.get(Participation,r.author_participation_id)
    return {'id':r.id,'task_id':r.task_id,'author_participation_id':r.author_participation_id,'author_name':author.member.name,
      'recipient_participation_id':r.recipient_participation_id,'recipient_name':recipient.member.name,'recipient_ended':recipient.ended_at is not None and (cutoff is None or utc(recipient.ended_at)<cutoff),
      'kind':r.kind,'subject':r.subject,'body':r.body,'deadline':iso(r.deadline),'author':r.author,'context_id':r.context_id,
      'created_at':iso(r.created_at),'events':[ev_data(e) for e in events],
      'state':next((e.kind for e in reversed(events) if e.kind in ('close','cancel')),'open')}

def event_map(db,project_id):
    result={}
    for e in db.scalars(select(WorkRequestEvent).where(WorkRequestEvent.project_id==project_id).order_by(WorkRequestEvent.occurred_at,WorkRequestEvent.id)):
        result.setdefault(e.request_id,[]).append(e)
    return result

@router.get('')
def list_requests(project_id:int,db:Session=Depends(get_db)):
    project_exists(db,project_id); events=event_map(db,project_id)
    return [req_data(db,r,events.get(r.id,[])) for r in db.scalars(select(WorkRequest).where(WorkRequest.project_id==project_id).order_by(WorkRequest.id.desc()))]

@router.post('',status_code=201)
def create(project_id:int,data:Create,db:Session=Depends(get_db)):
    lock(db);project_exists(db,project_id)
    prior=db.scalar(select(WorkRequest).where(WorkRequest.project_id==project_id,WorkRequest.idempotency_key==data.idempotency_key))
    if prior:
        same=(prior.task_id,prior.author_participation_id,prior.recipient_participation_id,prior.kind,prior.subject,prior.body,utc(prior.deadline),prior.author)==(data.task_id,data.author_participation_id,data.recipient_participation_id,data.kind,data.subject,data.body,data.deadline,data.author)
        if not same: raise HTTPException(409,'Ключ уже використано з іншим змістом')
        return req_data(db,prior,event_map(db,project_id).get(prior.id,[]))
    if data.task_id is not None:
        task=db.get(Task,data.task_id)
        if not task or task.project_id!=project_id: raise HTTPException(404,'Завдання не знайдено в проєкті')
    for pid in (data.author_participation_id,data.recipient_participation_id):
        p=db.get(Participation,pid)
        if not p or p.project_id!=project_id or p.ended_at is not None: raise HTTPException(422,'Автор і адресат мають бути активними учасниками проєкту')
    at=now()
    if data.deadline <= at: raise HTTPException(422,'Строк відповіді має бути в майбутньому')
    r=WorkRequest(project_id=project_id,context_id=context_id(db,project_id),created_at=at,**data.model_dump())
    db.add(r);db.commit();db.refresh(r)
    return req_data(db,r,[])

@router.post('/{request_id}/events',status_code=201)
def action(project_id:int,request_id:int,data:Action,db:Session=Depends(get_db)):
    lock(db);project_exists(db,project_id);r=db.get(WorkRequest,request_id)
    if not r or r.project_id!=project_id: raise HTTPException(404,'Запит не знайдено в проєкті')
    prior=db.scalar(select(WorkRequestEvent).where(WorkRequestEvent.project_id==project_id,WorkRequestEvent.idempotency_key==data.idempotency_key))
    if prior:
        if (prior.request_id,prior.kind,prior.body,prior.author)!=(request_id,data.kind,data.body,data.author): raise HTTPException(409,'Ключ уже використано з іншим змістом')
        return ev_data(prior)
    events=event_map(db,project_id).get(request_id,[])
    if any(e.kind in ('close','cancel') for e in events): raise HTTPException(409,'Запит уже закрито або скасовано')
    if data.kind in ('reply','cancel') and not data.body: raise HTTPException(422,'Введіть текст відповіді або причину скасування')
    if data.kind=='close' and not any(e.kind=='reply' for e in events): raise HTTPException(409,'Спочатку потрібно відповісти')
    e=WorkRequestEvent(project_id=project_id,request_id=request_id,kind=data.kind,body=data.body,author=data.author,
                       context_id=context_id(db,project_id),occurred_at=now(),idempotency_key=data.idempotency_key)
    db.add(e);db.commit();db.refresh(e);return ev_data(e)

def run_data(r):
    return {'id':r.id,'period_id':r.period_id,'calculated_at':iso(r.calculated_at),'methodology':r.methodology,'snapshot':json.loads(r.snapshot),'result':json.loads(r.result)}

@router.get('/analysis/runs')
def runs(project_id:int,db:Session=Depends(get_db)):
    project_exists(db,project_id)
    return [run_data(r) for r in db.scalars(select(CommunicationRun).where(CommunicationRun.project_id==project_id).order_by(CommunicationRun.id.desc()))]

def prepare_communications(project_id: int, period_id: int, db: Session, calculated):
    period = db.get(AnalysisPeriod, period_id)
    if not period or period.project_id!=project_id: raise HTTPException(404,'Період не знайдено')
    at=calculated;start=boundary(period.start_date);end=boundary(period.end_date+timedelta(days=1));cutoff=min(at,end)
    all_events=event_map(db,project_id)
    requests=[r for r in db.scalars(select(WorkRequest).where(WorkRequest.project_id==project_id).order_by(WorkRequest.id)) if utc(r.created_at)<cutoff]
    rows=[]; snapshot_requests=[]
    for r in requests:
        events=[e for e in all_events.get(r.id,[]) if utc(e.occurred_at)<cutoff]
        reply=next((e for e in events if e.kind=='reply'),None);cancel=next((e for e in events if e.kind=='cancel'),None)
        rows.append({'id':r.id,'created_at':utc(r.created_at),'deadline':utc(r.deadline),'responded_at':utc(reply.occurred_at) if reply else None,'cancelled_at':utc(cancel.occurred_at) if cancel else None})
        snapshot_requests.append(req_data(db,r,events,cutoff))
    result=communications(rows,start,end,cutoff)
    in_scope=[r for r in rows if start<=r['deadline']<end and r['deadline']<=cutoff]
    excluded=[r['id'] for r in in_scope if r['cancelled_at'] is not None and r['cancelled_at']<=r['deadline']]
    result.update({'excluded_ids':excluded,'excluded':len(excluded),'exclusion_reason':'Скасовано до строку або в момент строку',
      'period':{'id':period.id,'name':period.name,'start_date':period.start_date.isoformat(),'end_date':period.end_date.isoformat()},'cutoff':iso(cutoff),'preliminary':at<end})
    contexts=[{'id':c.id,'version':c.version,'stage':c.stage,'conditions':c.conditions,'reason':c.reason,'effective_at':iso(c.effective_at),'team':json.loads(c.team_snapshot)} for c in db.scalars(select(ContextVersion).where(ContextVersion.project_id==project_id)) if utc(c.effective_at)<cutoff]
    snapshot={'timezone':'Europe/Kyiv','cutoff':iso(cutoff),'parameters':{'period':'[start,end)','event_cutoff':'event < cutoff','deadline_due':'deadline <= cutoff','cancel_exclusion':'cancel <= deadline'},'requests':snapshot_requests,'contexts':contexts}
    return result, snapshot

@router.post('/analysis/runs/{period_id}',status_code=201)
def calculate(project_id: int, period_id: int, db: Session = Depends(get_db)):
    lock(db); project_exists(db, project_id)
    calculated = now()
    result, snapshot = prepare_communications(project_id, period_id, db, calculated)
    run = CommunicationRun(project_id=project_id, period_id=period_id, calculated_at=calculated, methodology='request-response-v1', snapshot=json.dumps(snapshot, ensure_ascii=False), result=json.dumps(result, ensure_ascii=False))
    db.add(run); db.commit(); db.refresh(run)
    return run_data(run)
