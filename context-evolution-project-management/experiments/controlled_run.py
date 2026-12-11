"""Fixed controlled-baseline comparison; never reads or writes user databases."""
import argparse
import csv
import hashlib
import json
import os
import platform
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'backend'))
sys.path.insert(0, str(ROOT/'experiments'))
from app.analytics_core import Parameters
from controlled_adapter import calculate_controlled, event_intervals
from engine import SCENARIOS, METHODS, VERSION, generate, visible, calculate, evaluate, summarize

SOURCE_ID = 'main-20261121T154101151509Z'
SOURCE_SHA = '58a47e059d0901b23a876d6f5fc39a759905e955fab3d9df8ac9e5bd9856d128'
RESULTS = ROOT/'experiments'/'results'
V2_METHODS = ('controlled_fixed', 'controlled_accept')
ALL_METHODS = METHODS + V2_METHODS
NAMES = {'static':'A — Статична база', 'ewma':'B — EWMA без контексту',
         'context_ewma':'C — context_ewma v1', 'controlled_fixed':'D — v2 без прийняття',
         'controlled_accept':'E — Імітація безумовного прийняття кандидата'}
COLS = ('period','x','previous','theta','signal','status','streak','sufficient','baseline','candidate','applied_decisions')
CODE_FILES = ('experiments/controlled_run.py','experiments/controlled_adapter.py','experiments/engine.py',
              'backend/app/controlled_core.py','backend/app/analytics_core.py')


def digest(data): return hashlib.sha256(data).hexdigest()
def encoded(data): return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
def save_json(path, obj): path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def frozen_config(mode):
    return {'name':'Керована база — розвідувальне порівняння' if mode == 'exploratory' else 'Керована база — перевірка нових seeds',
            'mode':mode, 'seed_start':0 if mode == 'exploratory' else 2000,
            'seed_end':99 if mode == 'exploratory' else 2099, 'version':'controlled-comparison-v1',
            'generator_version':VERSION, 'parameters':asdict(Parameters()), 'method_versions':{
                'static':'weighted-static-v1','ewma':'application-ewma-v1-no-context',
                'context_ewma':'application-ewma-v1','controlled_fixed':'controlled_context_ewma_v2',
                'controlled_accept':'controlled_context_ewma_v2+synthetic-unconditional-acceptance'},
            'scenarios':list(SCENARIOS),'calibration_periods':5,'figure_seed':0 if mode == 'exploratory' else 2000,
            'source_run':SOURCE_ID if mode == 'exploratory' else None,
            'source_results_sha256':SOURCE_SHA if mode == 'exploratory' else None,
            'code_sha256':{p:digest((ROOT/p).read_bytes()) for p in CODE_FILES},
            'python':platform.python_version(), 'policy':'first candidate after each context change; effective next eligible period; no hidden labels'}


def load_old():
    data=(RESULTS/SOURCE_ID/'results.json').read_bytes()
    if digest(data) != SOURCE_SHA: raise RuntimeError('Хеш попереднього набору не збігається')
    return json.loads(data)


def calculate_all(data):
    inputs=visible(data); params=Parameters(); output={}
    for method in METHODS:
        output[method]=(calculate(inputs,method,params), [])
    for method in V2_METHODS:
        rows, events=calculate_controlled(inputs,params,unconditional=method == 'controlled_accept')
        event_intervals(inputs,rows,events)
        output[method]=(rows,events)
    return output


def verify_legacy(old, scenario, seed, output, data):
    columns=old['period_columns']
    for method in METHODS:
        historical=next(s for s in old['series'] if s['scenario']==scenario and s['seed']==seed and s['method']==method)
        rows=output[method][0]
        if [[r[c] for c in columns] for r in rows] != historical['periods'] or evaluate(data,rows) != historical['metrics']:
            raise RuntimeError(f'Розбіжність зі старим результатом {scenario} seed {seed} {method}')
        if scenario == 'S7' and evaluate(data,rows,True) != historical['eligible_metrics']:
            raise RuntimeError(f'Розбіжність S7 за придатними: {seed} {method}')


def write_csv(path, rows, fields):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); writer.writeheader(); writer.writerows(rows)


def report(folder, config, summary, events):
    def fmt(v): return '—' if v is None else f'{v:.3f}' if isinstance(v,float) else str(v)
    lines=['# Порівняння керованої бази на штучних даних','',
        f"Набір: {config['name']}, seeds {config['seed_start']}–{config['seed_end']}; конфігурацію і хеші коду зафіксовано до розрахунків у `config-frozen.json`. Перші п’ять періодів калібрувальні; метрики з шостого.",
        '',f"Джерело розвідувальних даних: {SOURCE_ID}, SHA-256 results.json `{SOURCE_SHA}`. Перевірочні seeds генерує той самий генератор без підбору параметрів.",
        '', 'A ініціалізує статичну базу зваженою часткою перших п’яти періодів; D та E ініціалізують B першим достатнім x. Тому порівняння не ізолює лише ефект керування контекстом. θ описує динаміку, B задає контрольний орієнтир.',
        '', 'E — імітація безумовного прийняття кандидата, а не модель правильного рішення керівника. Події синтетичні; політика не бачить сценарій, p чи мітки проблем. Без прийняття v2 може тривало сигналізувати, зокрема у S4; безумовне прийняття може зменшити сигнали і нормалізувати проблему S6.',
        '', '| Сценарій | Метод | Облік | TP / FP / FN / TN | Precision | Recall | F1 | Частка FP | Сигнали | Недостатні | Виявлено / пропущено епізодів | Затримка Q1 / медіана / Q3; n |',
        '|---|---|---|---|---:|---:|---:|---:|---:|---:|---|---|']
    for row in summary:
        m=row['metrics']; lines.append(f"| {row['scenario']} | {NAMES[row['method']]} | {'придатні' if row['eligible_only'] else 'усі'} | {m['tp']} / {m['fp']} / {m['fn']} / {m['tn']} | {fmt(m['precision'])} | {fmt(m['recall'])} | {fmt(m['f1'])} | {fmt(m['false_signal_rate'])} | {m['signal_periods']} | {m['insufficient_periods']} | {fmt(m['detected_rate'])} / {fmt(m['missed_rate'])} | {fmt(m['delay_q1'])} / {fmt(m['delay_median'])} / {fmt(m['delay_q3'])}; {m['delay_count']} |")
    lines += ['', '## Сигнали E в інтервалах відповідного контексту', '', 'Інтервал до рішення починається зі зміни контексту і закінчується перед періодом чинності; після — від періоду чинності до кінця цього контексту. Наведено сумарні сигнали та тривалості для всіх повторень із застосованим рішенням; інтервали різної довжини, тому порівнюйте також частки.', '', '| Сценарій | Подій | До: сигнали / періоди | Частка до | Після: сигнали / періоди | Частка після |', '|---|---:|---|---:|---|---:|']
    for scenario in SCENARIOS:
        e=[x for x in events if x['scenario']==scenario and x['effective_period'] is not None]
        bp=sum(x['before_periods'] for x in e); ap=sum(x['after_periods'] for x in e)
        bs=sum(x['before_signals'] for x in e); ass=sum(x['after_signals'] for x in e)
        lines.append(f"| {scenario} | {len(e)} | {bs} / {bp} | {fmt(bs/bp if bp else None)} | {ass} / {ap} | {fmt(ass/ap if ap else None)} |")
    lines += ['', '## Інтерпретація та межі', '', 'S2 — тривале погіршення без зміни контексту; S4 — нижчий рівень визначено прийнятним лише умовами генератора; S6 — проблема починається на межі контексту; S7 — недостатні періоди 16–18 залишаються в основній оцінці, а додатковий рядок охоплює лише придатні. Затримка епізоду рахована від фактичного початку проблеми. Нульові знаменники позначено «—».', '', 'Нові seeds перевіряють повторюваність у межах того самого генератора, а не практичну користь для реальних команд. Правильність людських рішень не оцінюється. Жодну універсальну перевагу не встановлено.', '']
    (folder/'report.md').write_text('\n'.join(lines),encoding='utf-8')


def figures(folder, payload):
    os.environ.setdefault('MPLCONFIGDIR',str(ROOT/'experiments'/'.mpl-cache'))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    seed=payload['config']['figure_seed']; figdir=folder/'figures'; figdir.mkdir()
    datasets={(d['scenario'],d['seed']):d['observations'] for d in payload['datasets']}
    for scenario in SCENARIOS:
        data=datasets[(scenario,seed)]; series=[s for s in payload['series'] if s['scenario']==scenario and s['seed']==seed]
        fig,axes=plt.subplots(5,1,figsize=(13,14),sharex=True,sharey=True,layout='constrained')
        for ax,method in zip(axes,ALL_METHODS):
            row=next(s for s in series if s['method']==method); points=[dict(zip(COLS,p)) for p in row['periods']]
            ax.plot([p['period'] for p in points],[p['x'] for p in points],color='#205b77',label='x',linewidth=1.2)
            if method!='static': ax.plot([p['period'] for p in points],[p['theta'] for p in points],color='#6c5295',label='θ',linewidth=1.5)
            if method=='static': ax.plot([p['period'] for p in points],[p['theta'] for p in points],color='#bd6d20',label='Статична база')
            if method in V2_METHODS: ax.plot([p['period'] for p in points],[p['baseline'] for p in points],color='#bd6d20',linestyle='--',label='B')
            ax.scatter([p['period'] for p in points if p['signal']],[p['x'] for p in points if p['signal']],marker='x',color='#a12f28',label='Сигнал',zorder=4)
            for i,d in enumerate(data):
                if d['problem']: ax.axvspan(d['period']-.5,d['period']+.5,color='#f6c7bd',alpha=.35)
                if i and d['context']!=data[i-1]['context']: ax.axvline(d['period']-.5,color='#333',linestyle='-.',label='Контекст')
            for event in row.get('events',[]):
                if event['effective_period'] is not None: ax.axvline(event['effective_period']-.5,color='#18864c',linestyle=':',label='Прийняття')
            ax.axvspan(.5,5.5,color='#dce7ef',alpha=.4); ax.set_ylim(0,1); ax.set_xlim(.5,40.5)
            ax.set_ylabel('Частка'); ax.set_title(NAMES[method]); ax.grid(alpha=.2); ax.legend(loc='lower left',fontsize=7,ncol=5)
        axes[-1].set_xlabel('Період'); fig.suptitle(f'{scenario}: штучні дані, seed {seed}; рожеве — проблема')
        fig.savefig(figdir/f'{scenario}.png',dpi=160); fig.savefig(figdir/f'{scenario}.svg'); plt.close(fig)


def run(mode):
    old=load_old() if mode=='exploratory' else None
    config=frozen_config(mode)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'); folder=RESULTS/f'{mode}-{stamp}'; folder.mkdir(parents=True,exist_ok=False)
    save_json(folder/'config-frozen.json',config)  # Before generating or inspecting holdout data.
    old_datasets={(d['scenario'],d['seed']):d['observations'] for d in old['datasets']} if old else {}
    datasets=[]; series=[]; summary=[]; all_events=[]; period_rows=[]
    for scenario in SCENARIOS:
        groups={}
        for seed in range(config['seed_start'],config['seed_end']+1):
            data=old_datasets[(scenario,seed)] if old else generate(scenario,seed)
            datasets.append({'scenario':scenario,'seed':seed,'sha256':digest(encoded(data)),'observations':data})
            outputs=calculate_all(data)
            if old: verify_legacy(old,scenario,seed,outputs,data)
            for method,(rows,events) in outputs.items():
                metrics=evaluate(data,rows); eligible=evaluate(data,rows,True) if scenario=='S7' else None
                groups.setdefault((method,False),[]).append(metrics)
                if eligible is not None: groups.setdefault((method,True),[]).append(eligible)
                for event in events: all_events.append({'scenario':scenario,'seed':seed,'method':method,**event})
                parameters=asdict(Parameters()); parameters['alpha']=None if method=='static' else parameters['alpha']
                series.append({'scenario':scenario,'seed':seed,'method':method,'parameters':parameters,'metrics':metrics,'eligible_metrics':eligible,'events':events,'periods':[[r.get(c) for c in COLS] for r in rows]})
                for truth,r in zip(data,rows):
                    ep=truth['episode'] or [None,None]
                    period_rows.append({'scenario':scenario,'seed':seed,'method':method,**truth,**r,'episode_start':ep[0],'episode_end':ep[1], 'candidate':json.dumps(r.get('candidate'),ensure_ascii=False),'applied_decisions':json.dumps(r.get('applied_decisions',[]))})
        for (method,eligible),metrics in groups.items():
            params=asdict(Parameters()); params['alpha']=None if method=='static' else params['alpha']
            summary.append({'scenario':scenario,'method':method,'parameters':params,'eligible_only':eligible,'metrics':summarize(metrics)})
        print(f'{mode}: {scenario} завершено',flush=True)
    payload={'config':config,'period_columns':COLS,'datasets':datasets,'series':series,'summary':summary}
    (folder/'results.json').write_bytes(encoded(payload)); save_json(folder/'manifest.json',{'config':config,'summary':summary})
    save_json(folder/'input-hashes.json',{'dataset_hashes':[{'scenario':d['scenario'],'seed':d['seed'],'sha256':d['sha256']} for d in datasets], 'datasets_sha256':digest(encoded(datasets))})
    save_json(folder/'synthetic-events.json',all_events)
    write_csv(folder/'periods.csv',period_rows,['scenario','seed','method','period','n_eligible','n_on_time','x','context','p','problem','episode_start','episode_end','previous','theta','baseline','signal','status','streak','sufficient','candidate','applied_decisions'])
    write_csv(folder/'summary.csv',[{'scenario':s['scenario'],'method':s['method'],**s['parameters'],'eligible_only':s['eligible_only'],**s['metrics']} for s in summary],['scenario','method','alpha','delta','k','n_min','eligible_only']+list(summary[0]['metrics']))
    write_csv(folder/'synthetic-events.csv',[{**e,'candidate':json.dumps(e['candidate'],ensure_ascii=False)} for e in all_events],['scenario','seed','method','id','synthetic','decision','context_id','formed_period','formed_at_end','effective_period','effective_at','baseline_before','baseline_after','before_periods','before_signals','after_periods','after_signals','candidate'])
    report(folder,config,summary,all_events); figures(folder,payload)
    print(f'Готово: {folder}',flush=True)
    return folder


if __name__ == '__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--mode',choices=['exploratory','verification','all'],default='all'); args=parser.parse_args()
    for mode in (['exploratory','verification'] if args.mode=='all' else [args.mode]): run(mode)
