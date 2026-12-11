"""Create an artificial demonstration in a new dedicated database only."""
import os
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.models import Project, ContextVersion, AnalysisPeriod, Task, TaskEvent

ROOT = Path(__file__).resolve().parent
DEMO = ROOT / 'analytics-demo.db'
KYIV = ZoneInfo('Europe/Kyiv')


def moment(day, hour=0):
    return datetime.combine(day, time(hour), KYIV).astimezone(timezone.utc)


def main():
    # O_EXCL ensures neither the user database nor a previous demo can be overwritten.
    try:
        fd = os.open(DEMO, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise SystemExit('Демонстраційна база вже існує. Вона не змінена.')
    os.close(fd)
    env = os.environ.copy(); env['DATABASE_URL'] = f'sqlite:///{DEMO.as_posix()}'
    subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=ROOT, env=env, check=True)
    engine = create_engine(env['DATABASE_URL'])
    with Session(engine) as db:
        first = date(2025, 1, 6)
        p = Project(name='ШТУЧНА ДЕМОНСТРАЦІЯ — своєчасність', description='Відтворювані синтетичні дані, не результати реального проєкту.', stage='Демонстрація', conditions='', created_at=moment(first - timedelta(days=1)))
        db.add(p); db.flush()
        a = ContextVersion(project_id=p.id, version=1, stage='Перший контекст', conditions='', reason='Штучні дані', effective_at=moment(first), team_snapshot='[]')
        db.add(a); db.flush()
        b = ContextVersion(project_id=p.id, version=2, previous_id=a.id, stage='Другий контекст', conditions='', reason='Штучна зміна контексту', effective_at=moment(first + timedelta(days=35)), team_snapshot='[]')
        db.add(b); db.flush()
        for i, n in enumerate([16, 16, 10, 10, 10, 15, 15, 15]):
            start = first + timedelta(days=7*i); due = start + timedelta(days=3)
            db.add(AnalysisPeriod(project_id=p.id, name=f'Демонстраційний період {i+1}', start_date=start, end_date=start+timedelta(days=6), closed_at=moment(start+timedelta(days=7))))
            cv = a if i < 5 else b
            for j in range(20):
                created = moment(start+timedelta(days=1), 9)
                t = Task(project_id=p.id, name=f'Штучне завдання {i+1}.{j+1}', initial_due_date=due, due_date=due, status='done' if j < n else 'todo', created_at=created, completed_at=moment(due, 12) if j < n else None)
                t.events = [TaskEvent(field='status', old_value=None, new_value='todo', occurred_at=created, context_version_id=cv.id)]
                if j < n: t.events.append(TaskEvent(field='status', old_value='todo', new_value='done', occurred_at=moment(due, 12), context_version_id=cv.id))
                db.add(t)
        db.commit()
    engine.dispose()
    print(f'Створено окрему штучну демонстраційну базу: {DEMO}')


if __name__ == '__main__':
    main()
