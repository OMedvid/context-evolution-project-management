import React, { useEffect, useState } from 'react'

type Task = { id: number; name: string }
type Member = { id: number; name: string }
type Period = { id: number; name: string; start_date: string; end_date: string }
type Entry = { id: number; kind: string; task_id: number | null; participation_id: number | null; period_id: number | null; hours: number; author: string; context_id: number | null; created_at: string }
type Row = { participation_id: number; name: string; planned_hours: number | null; capacity_hours: number | null; value: number | null; state: string }
type Run = { id: number; calculated_at: string; result: { period: Period; preliminary: boolean; cutoff: string; covered: number; total_members: number; planned_hours: number | null; capacity_hours: number | null; value: number | null; state: string; members: Row[] } }
const kinds: Record<string,string> = { estimate: 'Оцінка трудомісткості', plan: 'Планові години', capacity: 'Доступна місткість' }
const states: Record<string,string> = { no_data: 'Немає необхідних даних', available: 'Розраховано', zero_capacity: 'Нульова місткість', zero_capacity_with_work: 'Є робота за нульової місткості' }
const number = (n: number | null) => n === null ? 'немає даних' : n.toFixed(2)
async function api<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options)
  if (!response.ok) { const body = await response.json().catch(() => null); throw new Error(typeof body?.detail === 'string' ? body.detail : 'Не вдалося виконати запит') }
  return response.json()
}
export default function Workload({ projectId, tasks, team }: { projectId: number; tasks: Task[]; team: Member[] }) {
  const [periods, setPeriods] = useState<Period[]>([]), [entries, setEntries] = useState<Entry[]>([]), [runs, setRuns] = useState<Run[]>([])
  const [kind, setKind] = useState('estimate'), [task, setTask] = useState(''), [member, setMember] = useState(''), [period, setPeriod] = useState(''), [hours, setHours] = useState(''), [author, setAuthor] = useState('')
  const [error, setError] = useState(''), [busy, setBusy] = useState(false), [runId, setRunId] = useState<number | null>(null)
  const base = `/api/projects/${projectId}/workload`
  async function refresh() { const [p,e,r] = await Promise.all([api<Period[]>(`/api/projects/${projectId}/periods`), api<Entry[]>(`${base}/entries`), api<Run[]>(`${base}/runs`)]); setPeriods(p); setEntries(e); setRuns(r) }
  useEffect(() => { refresh().catch(e => setError(e.message)) }, [projectId])
  async function post(url: string, body?: object) { if (busy) return; setBusy(true); setError(''); try { const data = await api<Run | Entry>(url, { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body ?? {}) }); await refresh(); if (url.includes('/runs/')) setRunId(data.id) } catch (e) { setError(e instanceof Error ? e.message : 'Помилка') } finally { setBusy(false) } }
  function save(e: React.FormEvent) { e.preventDefault(); void post(`${base}/entries`, {kind, task_id: kind === 'estimate' || kind === 'plan' ? Number(task) : null, participation_id: kind !== 'estimate' ? Number(member) : null, period_id: kind !== 'estimate' ? Number(period) : null, hours: kind === 'no_plan' ? 0 : Number(hours), author}) }
  const run = runs.find(r => r.id === runId) ?? runs[0]
  return <><div className="section-title"><div><h2>Планове навантаження</h2><p>Явні плани й місткість у годинах; показник не оцінює продуктивність. Автори — неперевірені підписи.</p></div></div>
    {error && <div className="error" role="alert">{error}</div>}
    <section className="form-card"><div><h2>Новий запис</h2><p>Попередні значення залишаються в історії. Нуль потрібно вводити явно.</p></div><form onSubmit={save}>
      <label>Тип<select value={kind} onChange={e => setKind(e.target.value)}>{Object.entries(kinds).map(([k,v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      {kind !== 'capacity' && <label>Завдання<select required value={task} onChange={e => setTask(e.target.value)}><option value="">Оберіть</option>{tasks.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label>}
      {kind !== 'estimate' && <><label>Учасник<select required value={member} onChange={e => setMember(e.target.value)}><option value="">Оберіть</option>{team.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}</select></label><label>Період<select required value={period} onChange={e => setPeriod(e.target.value)}><option value="">Оберіть</option>{periods.map(p => <option key={p.id} value={p.id}>{p.name} ({p.start_date} — {p.end_date})</option>)}</select></label></>}
      <label>Години<input required type="number" min="0" step="any" value={hours} onChange={e => setHours(e.target.value)} /></label><label>Автор запису<input required maxLength={200} value={author} onChange={e => setAuthor(e.target.value)} /></label><button className="primary" disabled={busy}>Зберегти запис</button>
    </form></section>
    <section className="form-card"><div><h2>Збережений огляд</h2><p>Періоди створюються у вкладці «Аналітика». Запуск зберігає знімок і не змінюється після нових записів.</p></div><div><label>Період<select value={period} onChange={e => setPeriod(e.target.value)}><option value="">Оберіть</option>{periods.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label><button disabled={busy || !period} onClick={() => void post(`${base}/runs/${period}`)}>Зберегти розрахунок</button><label>Запуск<select value={run?.id ?? ''} onChange={e => setRunId(Number(e.target.value))}><option value="">Немає запусків</option>{runs.map(r => <option key={r.id} value={r.id}>№{r.id} · {new Date(r.calculated_at).toLocaleString('uk-UA')}</option>)}</select></label></div></section>
    {run ? <article className="task"><h3>{run.result.period.name}: {run.result.period.start_date} — {run.result.period.end_date} {run.result.preliminary && '· попередній'}</h3><p>Межа даних: {new Date(run.result.cutoff).toLocaleString('uk-UA')}. Охоплення: {run.result.covered} із {run.result.total_members} учасників.</p><p>План / місткість: {number(run.result.planned_hours)} / {number(run.result.capacity_hours)} год · {run.result.value === null ? states[run.result.state] : `${(run.result.value * 100).toFixed(1)}%`}</p>{run.result.members.length ? <ul>{run.result.members.map(m => <li key={m.participation_id}>{m.name}: {number(m.planned_hours)} / {number(m.capacity_hours)} год · {m.value === null ? states[m.state] : `${(m.value * 100).toFixed(1)}%`}</li>)}</ul> : <p>Немає учасників у періоді.</p>}</article> : <div className="empty">Збережених розрахунків ще немає.</div>}
    <details><summary>Історія записів ({entries.length})</summary>{entries.length ? <ul>{entries.map(e => <li key={e.id}>{new Date(e.created_at).toLocaleString('uk-UA')} · {kinds[e.kind]} · {e.hours} год · {e.author} · контекст {e.context_id ?? 'невідомий'}{e.task_id && ` · завдання №${e.task_id}`}{e.participation_id && ` · участь №${e.participation_id}`}{e.period_id && ` · період №${e.period_id}`}</li>)}</ul> : <p>Записів ще немає.</p>}</details>
  </>
}
