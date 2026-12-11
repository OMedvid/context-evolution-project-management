"""Journal for recommendations from saved multidimensional results."""
import json
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from .analytics import lock, iso, canonical
from .db import get_db
from .models import AdaptiveRun, AdaptiveResult, AdaptiveRecommendation, AdaptiveRecommendationDecision, AdaptiveActionOutcome
from .recommendations import DecisionIn, OutcomeIn
from .adaptive_recommendation_rules import generate, version

router=APIRouter(prefix='/api/projects/{project_id}/adaptive')

def get_run(db,project_id,run_id):
    run=db.get(AdaptiveRun,run_id)
    if not run or run.project_id!=project_id: raise HTTPException(404,'Запуск не знайдено')
    return run

def get_rec(db,project_id,rec_id):
    rec=db.get(AdaptiveRecommendation,rec_id)
    if not rec or rec.project_id!=project_id: raise HTTPException(404,'Рекомендацію не знайдено')
    result=db.get(AdaptiveResult,rec.result_id)
    if not result: raise HTTPException(404,'Результат не знайдено')
    get_run(db,project_id,result.run_id)
    return rec

def decision_data(db,d):
    outcomes=db.scalars(select(AdaptiveActionOutcome).where(AdaptiveActionOutcome.decision_id==d.id).order_by(AdaptiveActionOutcome.id)).all()
    return {'id':d.id,'decision':d.decision,'author':d.author,'comment':d.comment,'created_at':iso(d.created_at),
            'outcomes':[{'id':o.id,'status':o.status,'description':o.description,'author':o.author,'created_at':iso(o.created_at)} for o in outcomes]}

def rec_data(db,rec):
    result=db.get(AdaptiveResult,rec.result_id)
    decisions=db.scalars(select(AdaptiveRecommendationDecision).where(AdaptiveRecommendationDecision.recommendation_id==rec.id).order_by(AdaptiveRecommendationDecision.id)).all()
    return {'id':rec.id,'result_id':result.id,'run_id':result.run_id,'component':result.component,'rule_version':rec.rule_version,
        'title':rec.title,'explanation':rec.explanation,'steps':json.loads(rec.steps),'evidence':json.loads(rec.evidence),
        'created_at':iso(rec.created_at),'current_decision':decisions[-1].decision if decisions else None,
        'decisions':[decision_data(db,d) for d in decisions]}

@router.get('/runs/{run_id}/recommendations')
def list_recommendations(project_id:int,run_id:int,db:Session=Depends(get_db)):
    get_run(db,project_id,run_id)
    rows=db.scalars(select(AdaptiveRecommendation).join(AdaptiveResult,AdaptiveResult.id==AdaptiveRecommendation.result_id).where(AdaptiveRecommendation.project_id==project_id,AdaptiveResult.run_id==run_id).order_by(AdaptiveResult.id,AdaptiveRecommendation.id)).all()
    return [rec_data(db,r) for r in rows]

@router.post('/runs/{run_id}/recommendations')
def generate_recommendations(project_id:int,run_id:int,db:Session=Depends(get_db)):
    lock(db);run=get_run(db,project_id,run_id);snapshot=json.loads(run.snapshot)
    for row in db.scalars(select(AdaptiveResult).where(AdaptiveResult.run_id==run.id).order_by(AdaptiveResult.id)):
        rule_version=version(row.component)
        if db.scalar(select(AdaptiveRecommendation.id).where(AdaptiveRecommendation.result_id==row.id,AdaptiveRecommendation.rule_version==rule_version)): continue
        rec=generate(json.loads(row.result),snapshot,run.id,row.id,project_id)
        if rec:
            db.add(AdaptiveRecommendation(project_id=project_id,result_id=row.id,rule_version=rule_version,title=rec['title'],explanation=rec['explanation'],steps=canonical(rec['steps']),evidence=canonical(rec['evidence'])))
    db.commit();return list_recommendations(project_id,run_id,db)

@router.post('/recommendations/{rec_id}/decisions')
def add_decision(project_id:int,rec_id:int,data:DecisionIn,db:Session=Depends(get_db)):
    lock(db);get_rec(db,project_id,rec_id)
    old=db.scalar(select(AdaptiveRecommendationDecision).where(AdaptiveRecommendationDecision.recommendation_id==rec_id,AdaptiveRecommendationDecision.idempotency_key==data.idempotency_key))
    if old:
        if (old.decision,old.author,old.comment)!=(data.decision,data.author,data.comment): raise HTTPException(409,'Ключ уже використано з іншим змістом')
        return decision_data(db,old)
    obj=AdaptiveRecommendationDecision(recommendation_id=rec_id,**data.model_dump());db.add(obj);db.commit();db.refresh(obj);return decision_data(db,obj)

@router.post('/recommendations/{rec_id}/decisions/{decision_id}/outcomes')
def add_outcome(project_id:int,rec_id:int,decision_id:int,data:OutcomeIn,db:Session=Depends(get_db)):
    lock(db);get_rec(db,project_id,rec_id);decision=db.get(AdaptiveRecommendationDecision,decision_id)
    if not decision or decision.recommendation_id!=rec_id: raise HTTPException(404,'Рішення не знайдено')
    old=db.scalar(select(AdaptiveActionOutcome).where(AdaptiveActionOutcome.decision_id==decision_id,AdaptiveActionOutcome.idempotency_key==data.idempotency_key))
    if old:
        if (old.status,old.description,old.author)!=(data.status,data.description,data.author): raise HTTPException(409,'Ключ уже використано з іншим змістом')
        return decision_data(db,decision)
    current=db.scalar(select(AdaptiveRecommendationDecision).where(AdaptiveRecommendationDecision.recommendation_id==rec_id).order_by(AdaptiveRecommendationDecision.id.desc()))
    if not current or current.id!=decision_id or decision.decision!='accepted': raise HTTPException(409,'Запис виконання дозволено лише для чинного прийнятого рішення')
    db.add(AdaptiveActionOutcome(decision_id=decision_id,**data.model_dump()));db.commit();return decision_data(db,decision)
