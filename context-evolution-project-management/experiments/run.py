"""Run with: .python/python.exe experiments/run.py --mode main|sensitivity|all"""
import argparse
import csv
import json
import os
import platform
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
sys.path.insert(0, str(ROOT / 'experiments'))
from app.analytics_core import Parameters
from engine import VERSION, SCENARIOS, METHODS, METHOD_NAMES, generate, visible, calculate, evaluate, summarize

RESULTS = ROOT / 'experiments' / 'results'
COLS = ('period', 'x', 'previous', 'theta', 'signal', 'status', 'streak', 'sufficient')


def parameters(mode, method):
    if mode == 'main': return [Parameters()]
    return [Parameters(alpha=a, delta=d, k=k) for a in ([.2] if method == 'static' else [.1,.2,.4]) for d in [.1,.15,.2] for k in [1,2,3]]


def values(row): return [row[c] for c in COLS]


def report(path, payload):
    def f(v): return '—' if v is None else f'{v:.3f}' if isinstance(v, float) else str(v)
    lines = ['# Експеримент на штучних агрегованих даних', '', f"Режим: {payload['config']['mode']}; seeds: {payload['config']['seed_start']}–{payload['config']['seed_end']}. П’ять періодів калібрування, оцінювання з шостого. Дані біноміальні, не імітують повну історію завдань.", '', 'Метрики обчислені із сумарних лічильників за повтореннями. Невизначені значення позначено «—». Квартилі затримки обчислені лінійною інтерполяцією серед виявлених епізодів.', '', '| Сценарій | Метод | α | δ | k | Облік | TP | FP | FN | TN | Precision | Recall | F1 | Частка FP | Сигналів | Недостатньо | Виявлено епізодів | Пропущено | Затримка Q1 / медіана / Q3 | n затримок |', '|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|']
    for row in payload['summary']:
        m=row['metrics']; p=row['parameters']
        cells=[row['scenario'],METHOD_NAMES[row['method']], '—' if row['method']=='static' else f(p['alpha']),f(p['delta']),p['k'], 'лише придатні' if row['eligible_only'] else 'усі',m['tp'],m['fp'],m['fn'],m['tn'],f(m['precision']),f(m['recall']),f(m['f1']),f(m['false_signal_rate']),m['signal_periods'],m['insufficient_periods'],f(m['detected_rate']),f(m['missed_rate']),f"{f(m['delay_q1'])} / {f(m['delay_median'])} / {f(m['delay_q3'])}",m['delay_count']]
        lines.append('| '+' | '.join(map(str,cells))+' |')
    if payload['config']['mode'] == 'main' and all((s, m) in {(r['scenario'], r['method']) for r in payload['summary']} for s in ('S4', 'S6') for m in METHODS):
        by={(r['scenario'],r['method']):r['metrics'] for r in payload['summary'] if not r['eligible_only']}
        lines += ['', '## Спостереження на цих даних', '', f"У S4 (зміна умов задана прийнятною) частка хибних сигналів: статична база {f(by[('S4','static')]['false_signal_rate'])}, EWMA без контексту {f(by[('S4','ewma')]['false_signal_rate'])}, EWMA з контекстом {f(by[('S4','context_ewma')]['false_signal_rate'])}.", f"У S6 (проблема одночасно зі зміною контексту) частка виявлених епізодів: статична база {f(by[('S6','static')]['detected_rate'])}, EWMA без контексту {f(by[('S6','ewma')]['detected_rate'])}, EWMA з контекстом {f(by[('S6','context_ewma')]['detected_rate'])}; періодний recall відповідно {f(by[('S6','static')]['recall'])}, {f(by[('S6','ewma')]['recall'])}, {f(by[('S6','context_ewma')]['recall'])}.", 'Статична база не адаптується і тому може довше сигналізувати, включно з прийнятною зміною умов. EWMA адаптується, тому після виявлення тривалого погіршення сигнал може зникати. Контекстний скид може зменшити сигнали в S4, але приховати проблему, що почалась одночасно зі зміною контексту в S6. Дивіться фактичні значення в таблиці: жоден із цих компромісів не гарантує переваги методу в усіх сценаріях.']
    lines += ['', 'Контекст у сценаріях задано явно, а не виявлено автоматично. У реальному проєкті зміна контексту сама по собі не доводить прийнятності падіння. Висновки обмежені штучними сценаріями; економічний ефект та ефективність рекомендацій не оцінювалися.', '']
    path.write_text('\n'.join(lines), encoding='utf-8')


def figures(folder):
    # Build only from the exported file, not the in-memory experiment.
    os.environ.setdefault('MPLCONFIGDIR', str(ROOT / 'experiments' / '.mpl-cache'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    payload = json.loads((folder/'results.json').read_text(encoding='utf-8'))
    datasets = {(d['scenario'],d['seed']):d['observations'] for d in payload['datasets']}
    figdir=folder/'figures'; figdir.mkdir(exist_ok=True)
    for scenario in SCENARIOS:
        dataset=datasets[(scenario,0)]; rows=[r for r in payload['series'] if r['scenario']==scenario and r['seed']==0]
        fig, axes=plt.subplots(3,1,figsize=(13,9),sharex=True,sharey=True,layout='constrained')
        for ax, method in zip(axes,METHODS):
            r=next(v for v in rows if v['method']==method); points=[dict(zip(COLS,p)) for p in r['periods']]
            xs=[p['period'] for p in points]
            ax.plot(xs,[p['x'] for p in points], color='#205b77',linestyle='-',label='x — своєчасність',linewidth=1.3)
            ax.plot(xs,[p['previous'] for p in points],color='#bd6d20',linestyle='--',label='Попередня база порівняння',linewidth=1.6)
            ax.plot(xs,[p['theta'] for p in points],color='#6c5295',linestyle=':',label='Оновлений θ / статична база',linewidth=2)
            ax.scatter([p['period'] for p in points if p['signal']],[p['x'] for p in points if p['signal']],marker='x',color='#a12f28',label='Сигнал',zorder=4)
            for i,d in enumerate(dataset):
                if d['problem']: ax.axvspan(d['period']-.5,d['period']+.5,color='#f6c7bd',alpha=.35,label='Проблемний період' if i == next(j for j,x in enumerate(dataset) if x['problem']) else None)
                if i and d['context'] != dataset[i-1]['context']: ax.axvline(d['period']-.5,color='#333333',linestyle='-.',label='Межа контексту')
            ax.axvspan(.5,5.5,color='#dce7ef',alpha=.4,label='Калібрування')
            ax.set_ylim(0,1); ax.set_xlim(.5,40.5); ax.set_ylabel('Частка'); ax.set_title(METHOD_NAMES[method]); ax.grid(alpha=.2)
        axes[0].legend(ncol=3,fontsize=8,loc='lower left'); axes[-1].set_xlabel('Номер тижневого періоду')
        fig.suptitle(f'{scenario} — штучні дані, seed 0'); fig.savefig(figdir/f'{scenario}.png',dpi=200); fig.savefig(figdir/f'{scenario}.svg'); plt.close(fig)


def run(mode):
    seeds = range(100) if mode == 'main' else range(1000,1030)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'); folder=RESULTS/f'{mode}-{stamp}'; folder.mkdir(parents=True,exist_ok=False)
    config={'name': 'Основний експеримент' if mode == 'main' else 'Чутливість параметрів', 'mode':mode,'seed_start':seeds.start,'seed_end':seeds.stop-1,'version':VERSION,'method_versions':{'static':'weighted-static-v1','ewma':'application-ewma-v1-no-context','context_ewma':'application-ewma-v1'},'n_min':5,'python':platform.python_version(),'generator':'random.Random, 50 незалежних випробувань Бернуллі на період','calibration_periods':5,'scenarios':list(SCENARIOS)}
    datasets=[]; series=[]; summary=[]
    with (folder/'periods.csv').open('w',encoding='utf-8-sig',newline='') as f:
        fields=['scenario','seed','method','alpha','delta','k','n_min','period','n_eligible','n_on_time','x','context','p','problem','episode_start','episode_end','previous','theta','signal','status','streak','sufficient']
        writer=csv.DictWriter(f,fieldnames=fields); writer.writeheader()
        for scenario in SCENARIOS:
            groups={}
            for seed in seeds:
                data=generate(scenario,seed); datasets.append({'scenario':scenario,'seed':seed,'observations':data}); inputs=visible(data)
                for method in METHODS:
                    for p in parameters(mode,method):
                        rows=calculate(inputs,method,p); m=evaluate(data,rows); eligible=evaluate(data,rows,True) if scenario=='S7' else None
                        a=asdict(p)
                        if method == 'static': a['alpha'] = None
                        key=(method,p.alpha,p.delta,p.k)
                        groups.setdefault(key,[]).append(m)
                        if eligible is not None: groups.setdefault(key+('eligible',),[]).append(eligible)
                        series.append({'scenario':scenario,'seed':seed,'method':method,'parameters':a,'metrics':m,'eligible_metrics':eligible,'periods':[values(r) for r in rows]})
                        for truth,r in zip(data,rows):
                            ep=truth['episode'] or [None,None]
                            writer.writerow({'scenario':scenario,'seed':seed,'method':method,'alpha':'' if method=='static' else p.alpha,'delta':p.delta,'k':p.k,'n_min':p.n_min,'period':truth['period'],'n_eligible':truth['n_eligible'],'n_on_time':truth['n_on_time'],'x':truth['x'],'context':truth['context'],'p':truth['p'],'problem':truth['problem'],'episode_start':ep[0],'episode_end':ep[1], **{k:r[k] for k in ('previous','theta','signal','status','streak','sufficient')}})
            for key, rows in groups.items():
                method,a,d,k=key[:4]; summary.append({'scenario':scenario,'method':method,'parameters':{'alpha':None if method=='static' else a,'delta':d,'k':k,'n_min':5},'eligible_only':len(key)>4,'metrics':summarize(rows)})
            print(f'{mode}: {scenario} завершено',flush=True)
    payload={'config':config,'period_columns':COLS,'datasets':datasets,'series':series,'summary':summary}
    (folder/'results.json').write_text(json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False),encoding='utf-8')
    (folder/'manifest.json').write_text(json.dumps({'config':config,'summary':summary},ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    with (folder/'summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
        fields=['scenario','method','alpha','delta','k','n_min','eligible_only']+list(summary[0]['metrics'])
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for row in summary: writer.writerow({'scenario':row['scenario'],'method':row['method'],**row['parameters'],'eligible_only':row['eligible_only'],**row['metrics']})
    report(folder/'report.md',payload)
    if mode == 'main': figures(folder)
    print(f'Готово: {folder}',flush=True)
    return folder


if __name__ == '__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--mode',choices=['main','sensitivity','all'],default='all'); args=parser.parse_args()
    for mode in (['main','sensitivity'] if args.mode=='all' else [args.mode]): run(mode)
