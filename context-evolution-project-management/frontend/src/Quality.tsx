import React, { useEffect, useRef, useState } from 'react'

type Decision = { id:number; outcome:string; author:string; comment:string; reason:string; context_id:number|null; decided_at:string }
type Cycle = { id:number; author:string; comment:string; context_id:number|null; submitted_at:string; decision:Decision|null }
type Period = { id:number; name:string; start_date:string; end_date:string }
type Item = { task_id:number; task_name:string; outcome?:string; submitted_at?:string }
type Run = { id:number; calculated_at:string; result:{ period:Period; cutoff:string; preliminary:boolean; value:number|null; numerator:number; denominator:number; first_decisions:Item[]; pending:Item[] } }
const when = (s:string) => new Date(s).toLocaleString('uk-UA')
const newKey = () => crypto.randomUUID()
async function request<T>(url:string, body?:object):Promise<T> {
  const response = await fetch(url, body ? { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body) } : undefined)
  if (!response.ok) { const data = await response.json().catch(() => null); throw new Error(typeof data?.detail === 'string' ? data.detail : 'Помилка запиту') }
  return response.json()
}
export function TaskReview({projectId, taskId, onChange}:{projectId:number; taskId:number; onChange?:()=>void}) {
  const [cycles,setCycles] = useState<Cycle[]>([]), [error,setError] = useState(''), [busy,setBusy] = useState(false)
  const [author,setAuthor] = useState(''), [comment,setComment] = useState(''), [reason,setReason] = useState(''), [outcome,setOutcome] = useState('accepted')
  const key = useRef(newKey()); const base=`/api/projects/${projectId}/quality`
  async function refresh() { setCycles(await request<Cycle[]>(`${base}/tasks/${taskId}/cycles`)) }
  useEffect(() => { refresh().catch(e => setError(e.message)) }, [projectId, taskId])
  const last=cycles[cycles.length-1], open=last && !last.decision
  async function submit(e:React.FormEvent) { e.preventDefault(); if (busy) return; setBusy(true); setError(''); try {
    const body = open ? {author,comment,outcome,reason,idempotency_key:key.current} : {author,comment,idempotency_key:key.current}
    await request(open ? `${base}/cycles/${last.id}/decision` : `${base}/tasks/${taskId}/cycles`, body)
    key.current=newKey(); setComment(''); setReason(''); await refresh(); onChange?.()
  } catch (e) { setError(e instanceof Error ? e.message : 'Помилка') } finally { setBusy(false) } }
  return <details><summary>Перевірка результату: {!last ? 'не передано' : open ? 'очікує рішення' : last.decision?.outcome === 'accepted' ? 'прийнято' : 'повернуто на доопрацювання'}</summary>
    <p>Перевірка не змінює статус завдання. Імена авторів є неперевіреними підписами.</p>
    {error && <div className="error" role="alert">{error}</div>}
    {(!last || open || last.decision?.outcome === 'returned') && <form onSubmit={submit}><label>Автор<input required maxLength={200} value={author} onChange={e=>setAuthor(e.target.value)} /></label><label>Коментар<input maxLength={5000} value={comment} onChange={e=>setComment(e.target.value)} /></label>{open && <><label>Рішення<select value={outcome} onChange={e=>setOutcome(e.target.value)}><option value="accepted">Прийнято</option><option value="returned">Повернуто на доопрацювання</option></select></label>{outcome==='returned' && <label>Причина повернення<input required maxLength={5000} value={reason} onChange={e=>setReason(e.target.value)} /></label>}</>}<button disabled={busy}>{open ? 'Зберегти рішення' : last ? 'Передати повторно' : 'Передати на перевірку'}</button></form>}
    {cycles.length ? <ol>{cycles.map(c=><li key={c.id}>Передано {when(c.submitted_at)} · {c.author} · контекст {c.context_id ?? 'невідомий'}{c.comment && ` · ${c.comment}`}{c.decision ? <div>{c.decision.outcome==='accepted' ? 'Прийнято' : 'Повернуто'} {when(c.decision.decided_at)} · {c.decision.author} · контекст {c.decision.context_id ?? 'невідомий'}{c.decision.reason && ` · причина: ${c.decision.reason}`}{c.decision.comment && ` · ${c.decision.comment}`}</div> : <div>Очікує перевірки</div>}</li>)}</ol> : <p>Історії перевірок ще немає.</p>}
  </details>
}
export function QualityOverview({projectId}:{projectId:number}) {
  const [periods,setPeriods]=useState<Period[]>([]), [runs,setRuns]=useState<Run[]>([]), [period,setPeriod]=useState(''), [runId,setRunId]=useState<number|null>(null), [busy,setBusy]=useState(false), [error,setError]=useState('')
  const base=`/api/projects/${projectId}/quality`
  async function refresh() { const [p,r]=await Promise.all([request<Period[]>(`/api/projects/${projectId}/periods`),request<Run[]>(`${base}/runs`)]); setPeriods(p);setRuns(r) }
  useEffect(()=>{refresh().catch(e=>setError(e.message))},[projectId])
  async function calculate() { if (busy || !period) return; setBusy(true);setError(''); try { const r=await request<Run>(`${base}/runs/${period}`,{}); await refresh();setRunId(r.id) } catch(e){setError(e instanceof Error?e.message:'Помилка')} finally {setBusy(false)} }
  const r=runs.find(x=>x.id===runId) ?? runs[0]
  return <><div className="section-title"><div><h2>Прийняття з першої перевірки</h2><p>Один аспект якості, а не повна оцінка продукту чи працівників. Статуси завдань не змінюються.</p></div></div>{error && <div className="error" role="alert">{error}</div>}
    <section className="form-card"><div><h2>Збережений розрахунок</h2><p>Періоди створюються у вкладці «Аналітика».</p></div><div><label>Період<select value={period} onChange={e=>setPeriod(e.target.value)}><option value="">Оберіть період</option>{periods.map(p=><option key={p.id} value={p.id}>{p.name} ({p.start_date} — {p.end_date})</option>)}</select></label><button disabled={busy || !period} onClick={()=>void calculate()}>Зберегти розрахунок</button><label>Запуск<select value={r?.id ?? ''} onChange={e=>setRunId(Number(e.target.value))}><option value="">Немає запусків</option>{runs.map(x=><option key={x.id} value={x.id}>№{x.id} · {when(x.calculated_at)}</option>)}</select></label></div></section>
    {r ? <article className="task"><h3>{r.result.period.name}: {r.result.period.start_date} — {r.result.period.end_date} {r.result.preliminary && '· попередній'}</h3><p>Межа даних: {when(r.result.cutoff)}. Q = {r.result.value===null ? 'не визначено: немає перших рішень' : `${(100*r.result.value).toFixed(1)}%`} · {r.result.numerator} / {r.result.denominator} завдань.</p><h3>Перші рішення ({r.result.first_decisions.length})</h3>{r.result.first_decisions.length ? <ul>{r.result.first_decisions.map(x=><li key={x.task_id}>{x.task_name}: {x.outcome==='accepted' ? 'прийнято' : 'повернуто'}</li>)}</ul> : <p>Рішень у періоді немає.</p>}<h3>Очікують перевірки на межі ({r.result.pending.length})</h3>{r.result.pending.length ? <ul>{r.result.pending.map(x=><li key={x.task_id}>{x.task_name} · передано {when(x.submitted_at!)}</li>)}</ul> : <p>Немає результатів, що очікують перевірки.</p>}</article> : <div className="empty">Збережених запусків ще немає.</div>}
  </>
}
