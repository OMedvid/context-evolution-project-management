import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .db import get_db
from .models import Project, AnalysisRun, AnalysisResult, Recommendation, RecommendationDecision, ActionOutcome
from .recommendation_rules import generate, RULE_CODE, RULE_VERSION

router = APIRouter(prefix='/api/projects/{project_id}')


def stamp(value):
    return value.isoformat() + ('Z' if value.tzinfo is None else '')


def lock(db):
    if db.bind.dialect.name == 'sqlite': db.execute(text('BEGIN IMMEDIATE'))


def run_or_404(db, project_id, run_id):
    run = db.get(AnalysisRun, run_id)
    if not run or run.project_id != project_id: raise HTTPException(404, 'Запуск аналізу не знайдено')
    return run


def rec_or_404(db, project_id, rec_id):
    rec = db.get(Recommendation, rec_id)
    if not rec or rec.project_id != project_id: raise HTTPException(404, 'Рекомендацію не знайдено')
    result = db.get(AnalysisResult, rec.result_id)
    if not result: raise HTTPException(404, 'Результат аналізу не знайдено')
    run_or_404(db, project_id, result.run_id)
    return rec


def generate_for_run(db, run):
    """Caller serializes writes and commits. Existing results are never overwritten."""
    name = db.get(Project, run.project_id).name
    params = json.loads(run.parameters)
    for row in db.scalars(select(AnalysisResult).where(AnalysisResult.run_id == run.id).order_by(AnalysisResult.id)):
        controlled = run.algorithm == 'controlled_context_ewma_v2'
        version = '2-controlled' if controlled else RULE_VERSION
        data = generate(json.loads(row.result_json), params, name, run.id, row.id, controlled=controlled)
        if not data: continue
        existing = db.scalar(select(Recommendation.id).where(Recommendation.result_id == row.id, Recommendation.rule_code == RULE_CODE, Recommendation.rule_version == version))
        if existing: continue
        db.add(Recommendation(project_id=run.project_id, result_id=row.id, rule_code=RULE_CODE, rule_version=version, title=data['title'], explanation=data['explanation'], steps=json.dumps(data['steps'], ensure_ascii=False), evidence=json.dumps(data['evidence'], ensure_ascii=False)))


def decision_data(db, decision):
    outcomes = db.scalars(select(ActionOutcome).where(ActionOutcome.decision_id == decision.id).order_by(ActionOutcome.id)).all()
    return {'id': decision.id, 'decision': decision.decision, 'author': decision.author, 'comment': decision.comment, 'created_at': stamp(decision.created_at), 'outcomes': [{'id': o.id, 'decision_id': o.decision_id, 'status': o.status, 'description': o.description, 'author': o.author, 'created_at': stamp(o.created_at)} for o in outcomes]}


def recommendation_data(db, rec):
    decisions = db.scalars(select(RecommendationDecision).where(RecommendationDecision.recommendation_id == rec.id).order_by(RecommendationDecision.id)).all()
    result = db.get(AnalysisResult, rec.result_id)
    return {'id': rec.id, 'result_id': rec.result_id, 'run_id': result.run_id, 'rule_code': rec.rule_code, 'rule_version': rec.rule_version, 'title': rec.title, 'explanation': rec.explanation, 'steps': json.loads(rec.steps), 'evidence': json.loads(rec.evidence), 'created_at': stamp(rec.created_at), 'current_decision': decisions[-1].decision if decisions else None, 'decisions': [decision_data(db, d) for d in decisions]}


@router.post('/analysis/runs/{run_id}/recommendations')
def generate_recommendations(project_id: int, run_id: int, db: Session = Depends(get_db)):
    lock(db); run = run_or_404(db, project_id, run_id)
    generate_for_run(db, run); db.commit()
    return list_recommendations(project_id, run_id, db)


@router.get('/analysis/runs/{run_id}/recommendations')
def list_recommendations(project_id: int, run_id: int, db: Session = Depends(get_db)):
    run_or_404(db, project_id, run_id)
    recs = db.scalars(select(Recommendation).join(AnalysisResult, Recommendation.result_id == AnalysisResult.id).where(Recommendation.project_id == project_id, AnalysisResult.run_id == run_id).order_by(AnalysisResult.id, Recommendation.id)).all()
    return [recommendation_data(db, r) for r in recs]


class SignedInput(BaseModel):
    author: str = Field(min_length=1, max_length=200)
    idempotency_key: str = Field(min_length=1, max_length=100)

    @field_validator('*', mode='before')
    @classmethod
    def trim(cls, v):
        return v.strip() if isinstance(v, str) else v


class DecisionIn(SignedInput):
    decision: Literal['accepted', 'rejected', 'clarification']
    comment: str = Field(min_length=3, max_length=5000)


class OutcomeIn(SignedInput):
    status: Literal['started', 'completed', 'not_completed', 'cancelled']
    description: str = Field(min_length=3, max_length=5000)


@router.post('/recommendations/{rec_id}/decisions')
def add_decision(project_id: int, rec_id: int, data: DecisionIn, db: Session = Depends(get_db)):
    lock(db); rec_or_404(db, project_id, rec_id)
    existing = db.scalar(select(RecommendationDecision).where(RecommendationDecision.recommendation_id == rec_id, RecommendationDecision.idempotency_key == data.idempotency_key))
    if existing:
        if (existing.decision, existing.author, existing.comment) != (data.decision, data.author, data.comment): raise HTTPException(409, 'Ключ запиту вже використано для іншого рішення')
        return decision_data(db, existing)
    row = RecommendationDecision(recommendation_id=rec_id, **data.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return decision_data(db, row)


@router.post('/recommendations/{rec_id}/decisions/{decision_id}/outcomes')
def add_outcome(project_id: int, rec_id: int, decision_id: int, data: OutcomeIn, db: Session = Depends(get_db)):
    lock(db); rec_or_404(db, project_id, rec_id)
    decision = db.get(RecommendationDecision, decision_id)
    if not decision or decision.recommendation_id != rec_id: raise HTTPException(404, 'Рішення не знайдено')
    existing = db.scalar(select(ActionOutcome).where(ActionOutcome.decision_id == decision_id, ActionOutcome.idempotency_key == data.idempotency_key))
    if existing:
        if (existing.status, existing.description, existing.author) != (data.status, data.description, data.author): raise HTTPException(409, 'Ключ запиту вже використано для іншого запису')
        return decision_data(db, decision)
    current = db.scalar(select(RecommendationDecision).where(RecommendationDecision.recommendation_id == rec_id).order_by(RecommendationDecision.id.desc()))
    if current.id != decision_id or decision.decision != 'accepted': raise HTTPException(409, 'Запис виконання дозволено лише для чинного прийнятого рішення')
    db.add(ActionOutcome(decision_id=decision_id, **data.model_dump())); db.commit()
    return decision_data(db, decision)
