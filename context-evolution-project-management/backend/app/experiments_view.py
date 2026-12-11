"""Read-only access to exported experiments, never arbitrary filesystem paths."""
import json
import re
from pathlib import Path
from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix='/api/experiments')
RESULTS = Path(__file__).resolve().parents[2] / 'experiments' / 'results'
RUN_ID = re.compile(r'^(main|sensitivity|exploratory|verification)-[0-9]{8}T[0-9]{12}Z$')


def folder_for(run_id):
    if not RUN_ID.fullmatch(run_id): raise HTTPException(404, 'Запуск не знайдено')
    root = RESULTS.resolve(); folder = RESULTS / run_id
    if folder.is_symlink() or not folder.is_dir() or folder.resolve().parent != root: raise HTTPException(404, 'Запуск не знайдено')
    return folder


def read_file(folder, name):
    path = folder / name
    if path.is_symlink() or not path.is_file() or path.resolve().parent != folder.resolve(): raise HTTPException(404, 'Результати запуску не знайдено')
    try: return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError): raise HTTPException(500, 'Не вдалося прочитати результати експерименту')


@router.get('/runs')
def list_runs():
    if not RESULTS.is_dir(): return []
    entries=[]
    for p in sorted(RESULTS.iterdir(), reverse=True):
        if not RUN_ID.fullmatch(p.name) or p.is_symlink() or not p.is_dir(): continue
        try: manifest = read_file(folder_for(p.name), 'manifest.json')
        except HTTPException: continue
        entries.append({'id':p.name,'config':manifest['config']})
    return entries


@router.get('/runs/{run_id}')
def get_run(run_id: str):
    return read_file(folder_for(run_id), 'manifest.json')


@router.get('/runs/{run_id}/series')
def get_series(run_id: str, scenario: str = Query(pattern='^S[1-7]$'), method: str = Query(pattern='^(static|ewma|context_ewma|controlled_fixed|controlled_accept)$'), seed: int = Query(ge=0, le=1000000), alpha: float = .2, delta: float = .15, k: int = 2):
    payload=read_file(folder_for(run_id), 'results.json')
    dataset=next((d for d in payload['datasets'] if d['scenario']==scenario and d['seed']==seed),None)
    row=next((r for r in payload['series'] if r['scenario']==scenario and r['seed']==seed and r['method']==method and r['parameters']['delta']==delta and r['parameters']['k']==k and (method=='static' or r['parameters']['alpha']==alpha)),None)
    if not dataset or not row: raise HTTPException(404,'Повторення або конфігурацію не знайдено')
    return {'config':payload['config'], 'observations':dataset['observations'], 'series':{**row, 'periods':[dict(zip(payload['period_columns'],p)) for p in row['periods']]}}
