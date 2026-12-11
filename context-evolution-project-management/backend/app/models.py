from datetime import date, datetime, timezone
from sqlalchemy import Date, DateTime, ForeignKey, String, Text, Integer, Float, Index, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base


def now():
    return datetime.now(timezone.utc)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    stage: Mapped[str] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    conditions: Mapped[str] = mapped_column(Text, default="")
    tasks: Mapped[list["Task"]] = relationship(back_populates="project")


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    initial_due_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    project: Mapped[Project] = relationship(back_populates="tasks")
    events: Mapped[list["TaskEvent"]] = relationship(back_populates="task", order_by="TaskEvent.id")


class TaskEvent(Base):
    __tablename__ = "task_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    field: Mapped[str] = mapped_column(String(20))
    old_value: Mapped[str | None] = mapped_column(String(100), nullable=True)
    new_value: Mapped[str] = mapped_column(String(100))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    context_version_id: Mapped[int | None] = mapped_column(ForeignKey("context_versions.id"), nullable=True)
    task: Mapped[Task] = relationship(back_populates="events")


class Member(Base):
    __tablename__ = "members"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    specialization: Mapped[str | None] = mapped_column(String(200), nullable=True)


class Participation(Base):
    __tablename__ = "participations"
    __table_args__ = (Index("uq_active_participation", "project_id", "member_id", unique=True, sqlite_where=text("ended_at IS NULL")),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"))
    role: Mapped[str] = mapped_column(String(20))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    member: Mapped[Member] = relationship()


class ContextVersion(Base):
    __tablename__ = "context_versions"
    __table_args__ = (Index("uq_context_project_version", "project_id", "version", unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    previous_id: Mapped[int | None] = mapped_column(ForeignKey("context_versions.id"), nullable=True)
    stage: Mapped[str] = mapped_column(String(120))
    conditions: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    team_snapshot: Mapped[str] = mapped_column(Text)


class Assignment(Base):
    __tablename__ = "assignments"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id"), index=True)
    participation_id: Mapped[int] = mapped_column(ForeignKey("participations.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    participation: Mapped[Participation] = relationship()


class AnalysisPeriod(Base):
    __tablename__ = "analysis_periods"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"
    __table_args__ = (Index("uq_analysis_input", "project_id", "input_hash", unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    input_hash: Mapped[str] = mapped_column(String(64))
    algorithm: Mapped[str] = mapped_column(String(40))
    parameters: Mapped[str] = mapped_column(Text)
    input_snapshot: Mapped[str] = mapped_column(Text)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AnalysisResult(Base):
    __tablename__ = "analysis_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("analysis_runs.id"), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey("analysis_periods.id"))
    previous_id: Mapped[int | None] = mapped_column(ForeignKey("analysis_results.id"), nullable=True)
    result_json: Mapped[str] = mapped_column(Text)


class BaselineCandidate(Base):
    __tablename__ = 'baseline_candidates'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('analysis_runs.id'), index=True)
    result_id: Mapped[int] = mapped_column(ForeignKey('analysis_results.id'), unique=True)
    context_id: Mapped[int] = mapped_column(ForeignKey('context_versions.id'))
    numerator: Mapped[int] = mapped_column(Integer)
    denominator: Mapped[int] = mapped_column(Integer)
    value: Mapped[float] = mapped_column(Float)
    evidence: Mapped[str] = mapped_column(Text)
    formed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class BaselineDecision(Base):
    __tablename__ = 'baseline_decisions'
    __table_args__ = (Index('uq_baseline_decision_key', 'project_id', 'idempotency_key', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey('baseline_candidates.id'))
    decision: Mapped[str] = mapped_column(String(20))
    author: Mapped[str] = mapped_column(String(200))
    justification: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Recommendation(Base):
    __tablename__ = 'recommendations'
    __table_args__ = (Index('uq_recommendation_rule', 'result_id', 'rule_code', 'rule_version', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    result_id: Mapped[int] = mapped_column(ForeignKey('analysis_results.id'), index=True)
    rule_code: Mapped[str] = mapped_column(String(80))
    rule_version: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str] = mapped_column(Text)
    steps: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RecommendationDecision(Base):
    __tablename__ = 'recommendation_decisions'
    __table_args__ = (Index('uq_decision_key', 'recommendation_id', 'idempotency_key', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    recommendation_id: Mapped[int] = mapped_column(ForeignKey('recommendations.id'), index=True)
    decision: Mapped[str] = mapped_column(String(20))
    author: Mapped[str] = mapped_column(String(200))
    comment: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ActionOutcome(Base):
    __tablename__ = 'action_outcomes'
    __table_args__ = (Index('uq_outcome_key', 'decision_id', 'idempotency_key', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    decision_id: Mapped[int] = mapped_column(ForeignKey('recommendation_decisions.id'), index=True)
    status: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(200))
    idempotency_key: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class WorkloadEntry(Base):
    """Append-only observations, including explicit zero values."""
    __tablename__ = 'workload_entries'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    task_id: Mapped[int | None] = mapped_column(ForeignKey('tasks.id'), nullable=True)
    participation_id: Mapped[int | None] = mapped_column(ForeignKey('participations.id'), nullable=True)
    period_id: Mapped[int | None] = mapped_column(ForeignKey('analysis_periods.id'), nullable=True)
    hours: Mapped[float] = mapped_column(Float)
    author: Mapped[str] = mapped_column(String(200))
    context_id: Mapped[int | None] = mapped_column(ForeignKey('context_versions.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class WorkloadRun(Base):
    __tablename__ = 'workload_runs'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('analysis_periods.id'))
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    methodology: Mapped[str] = mapped_column(String(50))
    snapshot: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)

class ReviewCycle(Base):
    __tablename__ = 'review_cycles'
    __table_args__ = (Index('uq_review_open_task', 'task_id', unique=True, sqlite_where=text('decided_at IS NULL')),
                      Index('uq_review_submit_key', 'project_id', 'idempotency_key', unique=True))
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey('tasks.id'), index=True)
    author: Mapped[str] = mapped_column(String(200))
    comment: Mapped[str] = mapped_column(Text)
    context_id: Mapped[int | None] = mapped_column(ForeignKey('context_versions.id'), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(100))

class ReviewDecision(Base):
    __tablename__ = 'review_decisions'
    __table_args__ = (Index('uq_review_decision_key', 'project_id', 'idempotency_key', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    cycle_id: Mapped[int] = mapped_column(ForeignKey('review_cycles.id'), unique=True)
    outcome: Mapped[str] = mapped_column(String(20))
    author: Mapped[str] = mapped_column(String(200))
    comment: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    context_id: Mapped[int | None] = mapped_column(ForeignKey('context_versions.id'), nullable=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    idempotency_key: Mapped[str] = mapped_column(String(100))

class QualityRun(Base):
    __tablename__ = 'quality_runs'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('analysis_periods.id'))
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    methodology: Mapped[str] = mapped_column(String(50))
    snapshot: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)

class WorkRequest(Base):
    __tablename__ = 'work_requests'
    __table_args__ = (Index('uq_work_request_key', 'project_id', 'idempotency_key', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey('tasks.id'), nullable=True)
    author_participation_id: Mapped[int] = mapped_column(ForeignKey('participations.id'))
    recipient_participation_id: Mapped[int] = mapped_column(ForeignKey('participations.id'))
    kind: Mapped[str] = mapped_column(String(20))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    author: Mapped[str] = mapped_column(String(200))
    context_id: Mapped[int | None] = mapped_column(ForeignKey('context_versions.id'), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    idempotency_key: Mapped[str] = mapped_column(String(100))

class WorkRequestEvent(Base):
    __tablename__ = 'work_request_events'
    __table_args__ = (Index('uq_work_request_event_key', 'project_id', 'idempotency_key', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    request_id: Mapped[int] = mapped_column(ForeignKey('work_requests.id'), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(200))
    context_id: Mapped[int | None] = mapped_column(ForeignKey('context_versions.id'), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    idempotency_key: Mapped[str] = mapped_column(String(100))

class CommunicationRun(Base):
    __tablename__ = 'communication_runs'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('analysis_periods.id'))
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    methodology: Mapped[str] = mapped_column(String(50))
    snapshot: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)

class BlockageObservation(Base):
    __tablename__ = 'blockage_observation'
    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class Blockage(Base):
    __tablename__ = 'blockages'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey('tasks.id'), index=True)
    category: Mapped[str] = mapped_column(String(30))
    explanation: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(200))
    context_id: Mapped[int | None] = mapped_column(ForeignKey('context_versions.id'), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    idempotency_key: Mapped[str] = mapped_column(String(100))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_author: Mapped[str | None] = mapped_column(String(200), nullable=True)
    end_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    end_context_id: Mapped[int | None] = mapped_column(ForeignKey('context_versions.id'), nullable=True)
    end_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    end_system: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (Index('uq_active_blockage', 'task_id', unique=True, sqlite_where=text('ended_at IS NULL')),
                      Index('uq_blockage_start_key', 'project_id', 'idempotency_key', unique=True),
                      Index('uq_blockage_end_key', 'project_id', 'end_key', unique=True))

class BlockageRun(Base):
    __tablename__ = 'blockage_runs'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('analysis_periods.id'))
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    methodology: Mapped[str] = mapped_column(String(50))
    snapshot: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)

class TeamProfileRun(Base):
    __tablename__ = 'team_profile_runs'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('analysis_periods.id'))
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    methodology: Mapped[str] = mapped_column(String(50))
    snapshot: Mapped[str] = mapped_column(Text)
    result: Mapped[str] = mapped_column(Text)


class AdaptiveCoverage(Base):
    __tablename__ = 'adaptive_coverage'
    component: Mapped[str] = mapped_column(String(1), primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AdaptiveRun(Base):
    __tablename__ = 'adaptive_runs'
    __table_args__ = (Index('uq_adaptive_run_hash', 'project_id', 'input_hash', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    algorithm: Mapped[str] = mapped_column(String(60))
    input_hash: Mapped[str] = mapped_column(String(64))
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    snapshot: Mapped[str] = mapped_column(Text)


class AdaptiveResult(Base):
    __tablename__ = 'adaptive_results'
    __table_args__ = (Index('uq_adaptive_result', 'run_id', 'period_id', 'component', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('adaptive_runs.id'), index=True)
    period_id: Mapped[int] = mapped_column(ForeignKey('analysis_periods.id'))
    component: Mapped[str] = mapped_column(String(1))
    result: Mapped[str] = mapped_column(Text)


class AdaptiveCandidate(Base):
    __tablename__ = 'adaptive_candidates'
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('adaptive_runs.id'))
    result_id: Mapped[int] = mapped_column(ForeignKey('adaptive_results.id'))
    component: Mapped[str] = mapped_column(String(1))
    context_id: Mapped[int] = mapped_column(ForeignKey('context_versions.id'))
    evidence: Mapped[str] = mapped_column(Text)
    formed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AdaptiveDecision(Base):
    __tablename__ = 'adaptive_decisions'
    __table_args__ = (Index('uq_adaptive_decision_key', 'project_id', 'idempotency_key', unique=True),
                      Index('uq_adaptive_candidate_decision', 'candidate_id', unique=True))
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey('adaptive_candidates.id'))
    decision: Mapped[str] = mapped_column(String(10))
    author: Mapped[str] = mapped_column(String(200))
    justification: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AdaptiveRecommendation(Base):
    __tablename__ = 'adaptive_recommendations'
    __table_args__ = (Index('uq_adaptive_recommendation_rule', 'result_id', 'rule_version', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey('projects.id'), index=True)
    result_id: Mapped[int] = mapped_column(ForeignKey('adaptive_results.id'))
    rule_version: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str] = mapped_column(Text)
    steps: Mapped[str] = mapped_column(Text)
    evidence: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AdaptiveRecommendationDecision(Base):
    __tablename__ = 'adaptive_recommendation_decisions'
    __table_args__ = (Index('uq_adaptive_rec_decision_key', 'recommendation_id', 'idempotency_key', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    recommendation_id: Mapped[int] = mapped_column(ForeignKey('adaptive_recommendations.id'), index=True)
    decision: Mapped[str] = mapped_column(String(20))
    author: Mapped[str] = mapped_column(String(200))
    comment: Mapped[str] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AdaptiveActionOutcome(Base):
    __tablename__ = 'adaptive_action_outcomes'
    __table_args__ = (Index('uq_adaptive_outcome_key', 'decision_id', 'idempotency_key', unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    decision_id: Mapped[int] = mapped_column(ForeignKey('adaptive_recommendation_decisions.id'), index=True)
    status: Mapped[str] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(200))
    idempotency_key: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
