"""One transaction and one timestamp for all team-profile components."""
import json
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from .db import get_db
from .analytics import boundary,utc,iso,lock,project_exists,make_snapshot
from .analytics_core import Parameters
from .models import AnalysisPeriod,ContextVersion,TeamProfileRun,now
from .workload import prepare_workload
from .quality import prepare_quality
from .communications import prepare_communications
from .blockages import prepare_blockages
from .team_profile_core import replay_profile

router=APIRouter(prefix='/api/projects/{project_id}/team-profile')

def profile_data(r):return {'id':r.id,'period_id':r.period_id,'calculated_at':iso(r.calculated_at),'methodology':r.methodology,'snapshot':json.loads(r.snapshot),'result':json.loads(r.result)}

@router.get('/runs')
def runs(project_id:int,db:Session=Depends(get_db)):
    project_exists(db,project_id)
    return [profile_data(r) for r in db.scalars(select(TeamProfileRun).where(TeamProfileRun.project_id==project_id).order_by(TeamProfileRun.id.desc()))]

def prepare_profile(project_id, period_id, db, at):
    p=db.get(AnalysisPeriod,period_id)
    if not p or p.project_id!=project_id:raise HTTPException(404,'Період не знайдено в проєкті')
    start=boundary(p.start_date);end=boundary(p.end_date+timedelta(days=1));cutoff=min(at,end)
    period={'id':p.id,'name':p.name,'start_date':str(p.start_date),'end_date':str(p.end_date)}
    prepared=[fn(project_id,period_id,db,at) for fn in (prepare_workload,prepare_quality,prepare_communications,prepare_blockages)]
    inputs={key:obj[1] for key,obj in zip(('L','Q','C','F'),prepared)}
    existing=make_snapshot(db,project_id,Parameters()) if p.closed_at is not None else {'observations':[]}
    inputs['T']=next((o for o in existing['observations'] if o['period']['id']==period_id),None)
    contexts=db.scalars(select(ContextVersion).where(ContextVersion.project_id==project_id).order_by(ContextVersion.effective_at,ContextVersion.version)).all()
    prior=[c for c in contexts if utc(c.effective_at)<=start]; inside=[c for c in contexts if start<utc(c.effective_at)<cutoff]
    relevant=([prior[-1]] if prior else [])+inside
    context_status=('unknown_mixed' if inside else 'unknown') if not prior else ('mixed' if inside else 'known')
    snap={'period':period,'start':iso(start),'end':iso(end),'cutoff':iso(cutoff),'preliminary':at<end,
      'timezone':'Europe/Kyiv','context_status':context_status,
      'contexts':[{'id':c.id,'version':c.version,'effective_at':iso(c.effective_at),'stage':c.stage,'conditions':c.conditions,'reason':c.reason,'team':json.loads(c.team_snapshot)} for c in relevant],
      'methodologies':{'T':'timeliness-cohort-v1','L':'planned-workload-v1','Q':'first-review-v1','C':'request-response-v1','F':'blockage-task-hours-v1'},'inputs':inputs}
    return snap

@router.post('/runs/{period_id}',status_code=201)
def create(project_id:int,period_id:int,db:Session=Depends(get_db)):
    lock(db);project_exists(db,project_id)
    at=now();snap=prepare_profile(project_id,period_id,db,at)
    # Round-trip through JSON so the stored form and the replay use identical values.
    serialized=json.dumps(snap,ensure_ascii=False,allow_nan=False);result=replay_profile(json.loads(serialized))
    run=TeamProfileRun(project_id=project_id,period_id=period_id,calculated_at=at,methodology='team-profile-v1',snapshot=serialized,result=json.dumps(result,ensure_ascii=False,allow_nan=False))
    db.add(run);db.commit();db.refresh(run);return profile_data(run)
