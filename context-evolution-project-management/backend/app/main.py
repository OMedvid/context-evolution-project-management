import json
from datetime import date
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload
from .db import get_db
from .models import Project, Task, TaskEvent, Member, Participation, ContextVersion, Assignment, now
from .analytics import router as analytics_router
from .recommendations import router as recommendation_router
from .experiments_view import router as experiments_router
from .workload import router as workload_router
from .quality import router as quality_router
from .communications import router as communications_router
from .blockages import router as blockage_router, close_on_done
from .team_profile import router as team_profile_router
from .multidimensional import router as multidimensional_router
from .adaptive_recommendations import router as adaptive_recommendations_router
from .models import Blockage

Status = Literal["todo", "in_progress", "blocked", "done"]
app = FastAPI(title="Контекст — API")
app.include_router(analytics_router)
app.include_router(recommendation_router)
app.include_router(experiments_router)
app.include_router(workload_router)
app.include_router(quality_router)
app.include_router(communications_router)
app.include_router(blockage_router)
app.include_router(team_profile_router)
app.include_router(multidimensional_router)
app.include_router(adaptive_recommendations_router)
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_methods=["*"], allow_headers=["*"])


class Input(BaseModel):
    @field_validator("*", mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value


class ProjectIn(Input):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    stage: str = Field(min_length=1, max_length=120)
    conditions: str = Field(default="", max_length=5000)


class ProjectOut(ProjectIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class TaskIn(Input):
    name: str = Field(min_length=1, max_length=200)
    initial_due_date: date
    status: Status


class TaskUpdate(Input):
    status: Status | None = None
    due_date: date | None = None
    participation_id: int | None = None


Role = Literal["leader", "performer", "analyst"]

class MemberIn(Input):
    name: str = Field(min_length=1, max_length=200)
    specialization: str | None = Field(default=None, max_length=200)

class TeamIn(Input):
    member_id: int
    role: Role

class RoleIn(Input):
    role: Role

class ContextIn(Input):
    stage: str = Field(min_length=1, max_length=120)
    conditions: str = Field(default="", max_length=5000)
    reason: str = Field(default="", max_length=5000)


def lock(db):
    if db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))

def stamp(value):
    return value.isoformat() + ("Z" if value.tzinfo is None else "") if value else None

def context(db, project, reason):
    db.flush()
    prev = db.scalar(select(ContextVersion).where(ContextVersion.project_id == project.id).order_by(ContextVersion.version.desc()))
    team = db.scalars(select(Participation).where(Participation.project_id == project.id, Participation.ended_at == None).order_by(Participation.id)).all()
    snapshot = [{"name": p.member.name, "specialization": p.member.specialization, "role": p.role} for p in team]
    version = ContextVersion(project_id=project.id, version=prev.version + 1 if prev else 1, previous_id=prev.id if prev else None, stage=project.stage, conditions=project.conditions, reason=reason, team_snapshot=json.dumps(snapshot, ensure_ascii=False))
    db.add(version); db.flush()
    return version

def current_context(db, project_id):
    return db.scalar(select(ContextVersion).where(ContextVersion.project_id == project_id).order_by(ContextVersion.version.desc()))

def participation_data(p):
    return {"id": p.id, "member_id": p.member_id, "name": p.member.name, "specialization": p.member.specialization, "role": p.role, "started_at": stamp(p.started_at), "ended_at": stamp(p.ended_at)}

def project_or_404(db, project_id):
    obj = db.get(Project, project_id)
    if not obj:
        raise HTTPException(404, "Проєкт не знайдено")
    return obj


def task_data(t, db):
    assignments = db.scalars(select(Assignment).where(Assignment.task_id == t.id).order_by(Assignment.id)).all()
    current = next((a for a in reversed(assignments) if a.ended_at is None), None)
    def assignment_data(a):
        p = a.participation
        return {"participation_id": p.id, "name": p.member.name, "role": p.role, "participation_ended": p.ended_at is not None, "started_at": stamp(a.started_at), "ended_at": stamp(a.ended_at)}
    active_blockage = db.scalar(select(Blockage).where(Blockage.task_id == t.id, Blockage.ended_at == None))
    return {"active_blockage_id": active_blockage.id if active_blockage else None, "id": t.id, "project_id": t.project_id, "name": t.name, "initial_due_date": t.initial_due_date, "due_date": t.due_date, "status": t.status, "completed_at": stamp(t.completed_at), "created_at": stamp(t.created_at), "assignee": assignment_data(current) if current else None, "assignments": [assignment_data(a) for a in assignments], "events": [{"id": e.id, "field": e.field, "old_value": e.old_value, "new_value": e.new_value, "occurred_at": stamp(e.occurred_at), "context_version_id": e.context_version_id, "context_version": db.get(ContextVersion, e.context_version_id).version if e.context_version_id else None} for e in t.events]}


@app.get("/api/projects", response_model=list[ProjectOut])
def projects(db: Session = Depends(get_db)):
    return db.scalars(select(Project).order_by(Project.id.desc())).all()


@app.post("/api/projects", response_model=ProjectOut, status_code=201)
def create_project(data: ProjectIn, db: Session = Depends(get_db)):
    lock(db)
    obj = Project(**data.model_dump())
    db.add(obj); db.flush(); context(db, obj, "Створення проєкту"); db.commit(); db.refresh(obj)
    return obj


@app.get("/api/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: int, db: Session = Depends(get_db)):
    return project_or_404(db, project_id)


@app.get("/api/projects/{project_id}/tasks")
def tasks(project_id: int, db: Session = Depends(get_db)):
    project_or_404(db, project_id)
    return [task_data(t, db) for t in db.scalars(select(Task).where(Task.project_id == project_id).options(selectinload(Task.events)).order_by(Task.id.desc())).all()]


@app.post("/api/projects/{project_id}/tasks", status_code=201)
def create_task(project_id: int, data: TaskIn, db: Session = Depends(get_db)):
    lock(db)
    project_or_404(db, project_id)
    cv = current_context(db, project_id)
    t = Task(project_id=project_id, name=data.name, initial_due_date=data.initial_due_date, due_date=data.initial_due_date, status=data.status, completed_at=now() if data.status == "done" else None)
    t.events = [TaskEvent(field="status", new_value=data.status, context_version_id=cv.id), TaskEvent(field="due_date", new_value=data.initial_due_date.isoformat(), context_version_id=cv.id)]
    db.add(t); db.commit(); db.refresh(t)
    return task_data(t, db)


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: int, data: TaskUpdate, db: Session = Depends(get_db)):
    lock(db)
    t = db.get(Task, task_id)
    if not t:
        raise HTTPException(404, "Завдання не знайдено")
    if not data.model_fields_set or any(getattr(data, field) is None for field in data.model_fields_set if field != "participation_id"):
        raise HTTPException(422, "Вкажіть статус або строк")
    cv = current_context(db, t.project_id)
    if "participation_id" in data.model_fields_set:
        current = db.scalar(select(Assignment).where(Assignment.task_id == t.id, Assignment.ended_at == None))
        target = db.get(Participation, data.participation_id) if data.participation_id is not None else None
        if data.participation_id is not None and (not target or target.project_id != t.project_id or target.ended_at is not None):
            raise HTTPException(422, "Виконавець має бути активним учасником цього проєкту")
        if (current.participation_id if current else None) != data.participation_id:
            old = current.participation.member.name if current else None
            if current: current.ended_at = now()
            if target: db.add(Assignment(task_id=t.id, participation_id=target.id))
            t.events.append(TaskEvent(field="assignee", old_value=old, new_value=target.member.name if target else "Без виконавця", context_version_id=cv.id))
    if data.status is not None and data.status != t.status:
        changed_at = now()
        if data.status == "done": close_on_done(db, t, changed_at, cv)
        t.events.append(TaskEvent(field="status", old_value=t.status, new_value=data.status, occurred_at=changed_at, context_version_id=cv.id))
        t.status = data.status
        t.completed_at = changed_at if data.status == "done" else None
    if data.due_date is not None and data.due_date != t.due_date:
        t.events.append(TaskEvent(field="due_date", old_value=t.due_date.isoformat(), new_value=data.due_date.isoformat(), context_version_id=cv.id))
        t.due_date = data.due_date
    db.commit(); db.refresh(t)
    return task_data(t, db)


@app.get("/api/members")
def members(db: Session = Depends(get_db)):
    return [{"id": m.id, "name": m.name, "specialization": m.specialization} for m in db.scalars(select(Member).order_by(Member.name, Member.id))]

@app.post("/api/members", status_code=201)
def create_member(data: MemberIn, db: Session = Depends(get_db)):
    lock(db)
    m = Member(**data.model_dump()); db.add(m); db.commit(); db.refresh(m)
    return {"id": m.id, "name": m.name, "specialization": m.specialization}

@app.get("/api/projects/{project_id}/team")
def team(project_id: int, db: Session = Depends(get_db)):
    project_or_404(db, project_id)
    return [participation_data(p) for p in db.scalars(select(Participation).where(Participation.project_id == project_id).order_by(Participation.id.desc()))]

@app.post("/api/projects/{project_id}/team", status_code=201)
def add_team(project_id: int, data: TeamIn, db: Session = Depends(get_db)):
    lock(db); project = project_or_404(db, project_id)
    member = db.get(Member, data.member_id)
    if not member: raise HTTPException(404, "Учасника не знайдено")
    if db.scalar(select(Participation).where(Participation.project_id == project_id, Participation.member_id == member.id, Participation.ended_at == None)):
        raise HTTPException(409, "Учасник уже входить до команди проєкту")
    p = Participation(project_id=project_id, member_id=member.id, role=data.role); db.add(p); db.flush()
    context(db, project, f"До команди додано: {member.name}"); db.commit(); db.refresh(p)
    return participation_data(p)

@app.patch("/api/participations/{participation_id}")
def change_role(participation_id: int, data: RoleIn, db: Session = Depends(get_db)):
    lock(db); p = db.get(Participation, participation_id)
    if not p or p.ended_at: raise HTTPException(404, "Активну участь не знайдено")
    if p.role == data.role: return participation_data(p)
    project = project_or_404(db, p.project_id); member = p.member
    p.ended_at = now(); db.flush()
    new = Participation(project_id=p.project_id, member_id=p.member_id, role=data.role, started_at=p.ended_at); db.add(new); db.flush()
    context(db, project, f"Змінено роль учасника: {member.name}"); db.commit(); db.refresh(new)
    return participation_data(new)

@app.post("/api/participations/{participation_id}/end")
def end_participation(participation_id: int, db: Session = Depends(get_db)):
    lock(db); p = db.get(Participation, participation_id)
    if not p or p.ended_at: raise HTTPException(404, "Активну участь не знайдено")
    p.ended_at = now(); context(db, project_or_404(db, p.project_id), f"Завершено участь: {p.member.name}"); db.commit()
    return participation_data(p)

@app.get("/api/projects/{project_id}/contexts")
def contexts(project_id: int, db: Session = Depends(get_db)):
    project_or_404(db, project_id)
    return [{"id": c.id, "version": c.version, "stage": c.stage, "conditions": c.conditions, "reason": c.reason, "effective_at": stamp(c.effective_at), "team": json.loads(c.team_snapshot)} for c in db.scalars(select(ContextVersion).where(ContextVersion.project_id == project_id).order_by(ContextVersion.version.desc()))]

@app.patch("/api/projects/{project_id}/context")
def update_context(project_id: int, data: ContextIn, db: Session = Depends(get_db)):
    lock(db); p = project_or_404(db, project_id)
    if p.stage != data.stage or p.conditions != data.conditions:
        if not data.reason: raise HTTPException(422, "Вкажіть причину зміни контексту")
        p.stage = data.stage; p.conditions = data.conditions; context(db, p, data.reason); db.commit(); db.refresh(p)
    return ProjectOut.model_validate(p)

