"""Pre-specified synthetic component comparison; never accesses application databases."""
import argparse, csv, gzip, hashlib, json, math, os, random, statistics, sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend'))
from app.multidimensional_core import Parameters,State,update

COMPONENTS=('T','L','Q','C','F'); METHODS=('A','B','C','D','E'); SCENARIOS=tuple('S'+str(i) for i in range(1,13))
START=date(2025,1,6); ALPHA=.2; DELTA=.15; K=2
BASE={'T':.8,'L':.8,'Q':.8,'C':.8,'F':.1}; BAD={'T':.5,'L':1.2,'Q':.5,'C':.5,'F':.4}
CHANGED={'S2':['T'],'S3':['Q'],'S4':['C'],'S5':['L'],'S6':['F'],'S7':['T'],'S8':['T'],'S9':['T'],'S10':['T','L','Q','C','F'],'S11':['T']}

def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def config():
 return {'version':'multidimensional-comparison-v1','scenarios':list(SCENARIOS),'components':list(COMPONENTS),'methods':list(METHODS),'periods':40,'start':str(START),
   'alpha':ALPHA,'delta':DELTA,'k':K,'minimum_count_denominator':5,'baseline':BASE,'adverse':BAD,
   'noise':'T/Q/C/F independent Bernoulli trials; L independent normal(0,0.04) on ratio, clipped at zero',
   'denominators':'50 for counts, 40 hours L; S11 T weeks 16–20 count=3; S12 count denominators repeat 20,50,80',
   'missing':'S12 weeks 10,22,30 all components; S11 T weeks 16–20 insufficient',
   'trajectory':'S2–S6 one component adverse weeks 16–40; S7 T adverse 16–18; S8 T 0.6 after 16 and context 2, labeled acceptable; S9 T 0.5 after 16 and context 2; S10 all adverse 16–40; S11 T adverse 16–40; S1/S12 stable',
   'labels':'S8 acceptable by construction; all other changes marked problematic; L label means elevated planned load only',
   'randomness':'separate random.Random SHA-256 seed(version,scenario,seed,component); no cross-component dependence specified',
   'policy':'E accepts first candidate after each context change without labels, after formation, effective next eligible period in same context',
   'metrics':'Periods 2–40; FN includes ineligible problem periods; FP denominator eligible nonproblem periods; recall also eligible only',
   'figure_seeds':{'exploratory':0,'verification':2000},'source_sha256':{str(p.relative_to(ROOT)):digest(p) for p in [Path(__file__).resolve(),ROOT/'backend/app/multidimensional_core.py']}}

def generate(scenario,seed,component):
 key=f'multi-v1:{scenario}:{seed}:{component}'; rng=random.Random(int(hashlib.sha256(key.encode()).hexdigest(),16)); obs=[]; labels=[]
 for t in range(1,41):
  changed=component in CHANGED.get(scenario,[]) and t>=16 and (scenario!='S7' or t<=18)
  level=(.6 if scenario=='S8' else BAD[component]) if changed else BASE[component]
  problem=changed and scenario!='S8'; context=2 if scenario in ('S8','S9') and t>=16 else 1
  missing=scenario=='S12' and t in (10,22,30)
  den=(40 if component=='L' else ([20,50,80][(t-1)%3] if scenario=='S12' else 50))
  if scenario=='S11' and component=='T' and 16<=t<=20:den=3
  numerator=round(max(0,level+rng.gauss(0,.04))*den,4) if component=='L' else sum(rng.random()<level for _ in range(den))
  obs.append({'period':t,'component':component,'context':context,'numerator':None if missing else numerator,'denominator':None if missing else den,'eligible':not missing and (component=='L' or den>=5)})
  labels.append({'period':t,'problem':problem,'level':level,'acceptable_change':bool(changed and scenario=='S8')})
 return obs,labels

def calculate(obs,method,alpha=ALPHA):
 state=State(); theta=baseline=None; streak=0; context=None; pending=None; events=[]; result=[]; accepted=False
 for o in obs:
  t=o['period'];x=o['numerator']/o['denominator'] if o['denominator'] else None; eligible=o['eligible']; changed=context is not None and o['context']!=context
  if method in ('D','E'):
   due=[]
   if pending and pending['context_id']!=o['context']:pending=None
   if eligible and pending:due=[pending];pending=None
   start=START+timedelta(days=7*(t-1))
   state,r=update(state,component=o['component'],start=start,end=start+timedelta(days=6),period_id=t,numerator=o['numerator'],denominator=o['denominator'],context_status='known',context_id=o['context'],eligible=eligible,reason='недостатньо даних' if not eligible else None,params=Parameters(alpha=alpha,delta=DELTA,k=K),decisions=due)
   if changed:accepted=False
   if due:
    events[-1]['effective_period']=t; events[-1]['baseline_before']=r['baseline_previous'];events[-1]['baseline_after']=r['baseline'];accepted=True
   if method=='E' and not accepted and pending is None and r['candidate']:
    pending={'id':len(events)+1,'component':o['component'],'context_id':o['context'],'decision':'accept','candidate':r['candidate']}
    events.append({'id':pending['id'],'context_id':o['context'],'formed_period':t,'effective_period':None,'candidate':r['candidate']})
   theta,baseline,streak=state.theta,state.baseline,state.streak
   row={'period':t,'x':x,'theta':theta,'baseline':baseline,'signal':r['signal'],'streak':streak,'eligible':eligible,'comparison':None if r['deviation'] is None else r['baseline']}
  else:
   signal=False;comparison=None
   if not eligible:streak=0
   elif baseline is None:baseline=theta=x;context=o['context'];streak=0
   elif method=='C' and changed:theta=x;streak=0;context=o['context']
   else:
    comparison=baseline if method=='A' else theta;d=(x-comparison) if o['component'] in ('L','F') else (comparison-x)
    streak=streak+1 if d>=DELTA-1e-12 else 0;signal=streak>=K
    if method in ('B','C'):theta=(1-alpha)*theta+alpha*x
    context=o['context']
   row={'period':t,'x':x,'theta':theta,'baseline':baseline if method=='A' else None,'signal':signal,'streak':streak,'eligible':eligible,'comparison':comparison}
  if eligible:context=o['context']
  result.append(row)
 return result,events

def ratio(n,d):return n/d if d else None

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=('exploratory','verification'),required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
 out=args.output;out.mkdir(parents=True,exist_ok=False); cfg=config();cfg.update({'mode':args.mode,'seeds':list(range(100) if args.mode=='exploratory' else range(2000,2100)), 'repeat_command':f'..\\.python\\python.exe ..\\experiments\\multidimensional_comparison.py --mode {args.mode} --output <new-output-directory>'})
 (out/'config-frozen.json').write_text(json.dumps(cfg,ensure_ascii=False,indent=2),encoding='utf8')
 aggregate=defaultdict(lambda:defaultdict(int)); examples={}; any_signal=defaultdict(int)
 paths=[out/n for n in ('inputs.jsonl.gz','labels.jsonl.gz','results.jsonl.gz','decisions.jsonl.gz')]
 with gzip.open(paths[0],'wt',encoding='utf8') as fi,gzip.open(paths[1],'wt',encoding='utf8') as fl,gzip.open(paths[2],'wt',encoding='utf8') as fr,gzip.open(paths[3],'wt',encoding='utf8') as fe:
  for scenario in SCENARIOS:
   for seed in cfg['seeds']:
    alerts={m:False for m in METHODS}
    for component in COMPONENTS:
     obs,labels=generate(scenario,seed,component);ident={'scenario':scenario,'seed':seed,'component':component}
     fi.write(canonical({**ident,'periods':obs})+'\n');fl.write(canonical({**ident,'periods':labels})+'\n')
     for method in METHODS:
      rows,events=calculate(obs,method);fr.write(canonical({**ident,'method':method,'periods':rows})+'\n')
      for event in events:fe.write(canonical({**ident,**event})+'\n')
      if seed==cfg['figure_seeds'][args.mode]:examples[(scenario,component,method)]=(rows,events)
      a=aggregate[(scenario,component,method)]; alerts[method]|=any(r['signal'] for r in rows[1:])
      for r,l in zip(rows[1:],labels[1:]):
       problem=l['problem'];sig=r['signal'];eligible=r['eligible']
       a['eligible']+=eligible;a['periods']+=1;a['tp']+=bool(sig and problem);a['fp']+=bool(sig and not problem);a['fn']+=bool(not sig and problem);a['tn']+=bool(not sig and not problem);a['eligible_problem']+=bool(eligible and problem);a['eligible_nonproblem']+=bool(eligible and not problem)
      starts=[i for i in range(1,40) if labels[i]['problem'] and not labels[i-1]['problem']]
      for begin in starts:
       end=begin
       while end<40 and labels[end]['problem']:end+=1
       detection=next((j for j in range(begin,end) if rows[j]['signal']),None);a['episodes']+=1
       if detection is None:a['missed']+=1
       else:a['detected']+=1;a['delay_sum']+=detection-begin
      if method=='E':
       for ev in events:
        if ev['effective_period'] is None:continue
        first=next((i+1 for i,o in enumerate(obs) if o['context']==ev['context_id']),ev['formed_period']); last=max(o['period'] for o in obs if o['context']==ev['context_id'])
        for i in range(first,last+1):
         if i<2:continue
         side='before' if i<ev['effective_period'] else 'after';a[side+'_periods']+=1;a[side+'_eligible']+=rows[i-1]['eligible'];a[side+'_signals']+=rows[i-1]['signal']
    if scenario=='S1':
     for method in METHODS:any_signal[method]+=alerts[method]
 summary=[]
 for (scenario,component,method),a in sorted(aggregate.items()):
  tp,fp,fn,tn=(a[x] for x in ('tp','fp','fn','tn'))
  summary.append({'scenario':scenario,'component':component,'method':method,**a,'precision':ratio(tp,tp+fp),'recall_all':ratio(tp,tp+fn),'recall_eligible':ratio(tp,a['eligible_problem']),'f1':ratio(2*tp,2*tp+fp+fn),'false_signal_rate':ratio(fp,a['eligible_nonproblem']),'coverage':ratio(a['eligible'],a['periods']),'episode_detection':ratio(a['detected'],a['episodes']),'mean_detected_delay':ratio(a['delay_sum'],a['detected'])})
 fields=sorted({key for row in summary for key in row});
 with (out/'summary.csv').open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(summary)
 (out/'s1-any-signal.json').write_text(json.dumps({m:{'runs_with_signal':any_signal[m],'runs':len(cfg['seeds']),'fraction':any_signal[m]/len(cfg['seeds'])} for m in METHODS},indent=2),encoding='utf8')
 # The labels and held-out seeds never enter methods; alpha check reuses fixed inputs.
 checks=[]
 for scenario in SCENARIOS:
  for component in COMPONENTS:
   obs,_=generate(scenario,cfg['figure_seeds'][args.mode],component)
   for method in ('D','E'):
    a,_=calculate(obs,method,.1);b,_=calculate(obs,method,.8)
    if [r['signal'] for r in a]!=[r['signal'] for r in b]:raise RuntimeError('alpha changed controlled signal')
    checks.append([scenario,component,method])
 (out/'alpha-check.json').write_text(json.dumps({'passed':True,'cases':checks,'alphas':[.1,.8]},indent=2),encoding='utf8')
 os.environ.setdefault('MPLCONFIGDIR',str(out.resolve()/'mpl-cache'))
 import matplotlib;matplotlib.use('Agg');import matplotlib.pyplot as plt
 figdir=out/'figures';figdir.mkdir()
 for scenario in SCENARIOS:
  fig,axes=plt.subplots(5,1,figsize=(11,13),sharex=True)
  for ax,component in zip(axes,COMPONENTS):
   rows,events=examples[(scenario,component,'E')];xs=[r['period'] for r in rows]
   ax.plot(xs,[r['x'] if r['eligible'] else float('nan') for r in rows],label='x');ax.plot(xs,[r['theta'] if r['eligible'] else float('nan') for r in rows],label='θ');ax.plot(xs,[r['baseline'] if r['eligible'] else float('nan') for r in rows],label='B')
   ax.scatter([r['period'] for r in rows if r['signal']],[r['x'] for r in rows if r['signal']],color='red',s=14,label='signal')
   for ev in events:
    if ev['effective_period']:ax.axvline(ev['effective_period'],color='purple',linestyle=':',alpha=.7)
   if scenario in ('S8','S9'):ax.axvline(16,color='grey',linestyle='--')
   ax.set_ylabel(component);ax.grid(alpha=.2)
  axes[0].legend(ncol=4,fontsize=8);fig.suptitle(f'{scenario} E seed {cfg["figure_seeds"][args.mode]} | dashed=context, dotted=decision; gaps=unavailable');axes[-1].set_xlabel('period');fig.tight_layout()
  for ext in ('png','svg'):fig.savefig(figdir/f'{scenario}.{ext}')
  plt.close(fig)
 lines=['# Багатовимірне порівняння на синтетичних даних','',f"Набір {args.mode}, seeds {cfg['seeds'][0]}–{cfg['seeds'][-1]}; конфігурація зафіксована до розрахунку.",'','Періоди 2–40. FN включає непридатні проблемні періоди; частка хибних сигналів має знаменник придатних періодів без проблем. Виявлення епізодів і затримка рахуються від фактичного початку; пропущені епізоди не мають затримки. Це синтетичні агрегати, не реальні команди.','','| Сценарій | Компонент | Метод | TP/FP/FN/TN | recall усі / придатні | FP частка | охоплення | епізоди виявлено / пропущено | середня затримка виявлених |','|---|---|---|---|---|---|---|---|---|']
 def fmt(x):return '—' if x is None else f'{x:.3f}'
 for s in summary:
  lines.append(f"| {s['scenario']} | {s['component']} | {s['method']} | {s['tp']}/{s['fp']}/{s['fn']}/{s['tn']} | {fmt(s['recall_all'])} / {fmt(s['recall_eligible'])} | {fmt(s['false_signal_rate'])} | {fmt(s['coverage'])} | {s.get('detected',0)} / {s.get('missed',0)} | {fmt(s['mean_detected_delay'])} |")
 lines+=['','## E до та після рішень','','| Сценарій | Компонент | До: сигнали / придатні / періоди | Після: сигнали / придатні / періоди |','|---|---|---|---|']
 for s in summary:
  if s['method']=='E' and s.get('after_periods',0):lines.append(f"| {s['scenario']} | {s['component']} | {s.get('before_signals',0)} / {s.get('before_eligible',0)} / {s.get('before_periods',0)} | {s.get('after_signals',0)} / {s.get('after_eligible',0)} / {s.get('after_periods',0)} |")
 lines+=['','## Сукупні сповіщення S1','','Частка повторень із хоча б одним сигналом серед п’яти компонентів: '+', '.join(f'{m}: {any_signal[m]}/{len(cfg["seeds"])}' for m in METHODS)+'.','','Перевірено: зміна α з 0,1 на 0,8 не змінила сигнали D/E на заздалегідь обраному seed; θ змінюється, рішення залежать від x та B. Результат не доводить практичної ефективності чи універсальної переваги.']
 (out/'report.md').write_text('\n'.join(lines),encoding='utf8')
 files=[p for p in out.rglob('*') if p.is_file() and 'mpl-cache' not in p.parts]
 (out/'hashes.json').write_text(json.dumps({str(p.relative_to(out)):digest(p) for p in files},indent=2),encoding='utf8')
 print('Created',out)
if __name__=='__main__':main()
