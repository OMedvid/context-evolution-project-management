"""Add reproducible interpretation derived from a completed summary."""
import csv,json,hashlib,sys
from pathlib import Path
p=Path(sys.argv[1]); rows=list(csv.DictReader((p/'summary.csv').open(encoding='utf-8-sig')))
def get(s,c,m):return next(r for r in rows if r['scenario']==s and r['component']==c and r['method']==m)
def pct(x):return f'{100*float(x):.1f}%'
a=get('S8','T','D');b=get('S8','T','E');c=get('S9','T','D');d=get('S9','T','E');e=get('S11','T','D');f=get('S2','T','D');g=get('S2','T','B');h=get('S7','T','D');i=get('S7','T','B'); s1=json.loads((p/'s1-any-signal.json').read_text(encoding='utf8'))
text=f'''## Інтерпретація за наперед заданими сценаріями

У S2/T D виявив сигнал хоча б раз у {pct(f['episode_detection'])} епізодів і сигналізував у {pct(f['recall_all'])} проблемних періодів; B — відповідно {pct(g['episode_detection'])} і {pct(g['recall_all'])}. Ці різні метрики показують, що коротка реакція EWMA може виявити епізод, але не утримувати сигнал протягом стійкої зміни.

У S7/T частка виявлених коротких епізодів: D {pct(h['episode_detection'])}, B {pct(i['episode_detection'])}; невиявлені епізоди наведено в таблиці. У S1 хоча б один сигнал серед п'яти компонентів з'явився в {s1['D']['runs_with_signal']}/{s1['D']['runs']} повторень D та {s1['B']['runs_with_signal']}/{s1['B']['runs']} B; спільну частку обчислено за повтореннями, а не за незалежними компонентами.

У S8/T допустимість зміни визначена генератором: D має частку хибних сигналів {pct(a['false_signal_rate'])}, E — {pct(b['false_signal_rate'])}. У S9/T зміна проблемна: recall за всіма проблемними періодами D {pct(c['recall_all'])}, E {pct(d['recall_all'])}; E до рішення мав {d.get('before_signals',0)}/{d.get('before_eligible',0)} сигналів на придатних періодах, після — {d.get('after_signals',0)}/{d.get('after_eligible',0)}. Автоматичне прийняття не бачить мітки та може нормалізувати задану проблему.

У S11/T D має recall за всіма проблемними періодами {pct(e['recall_all'])}, за придатними {pct(e['recall_eligible'])}: перші п'ять проблемних періодів задано недостатніми. Жоден із сценаріїв не встановлює практичної ефективності дій чи універсальної переваги методу.
'''
text += '\n## Precision та F1 за компонентами\n\n| Сценарій | Компонент | Метод | Precision | F1 |\n|---|---|---|---:|---:|\n'
for row in rows:
    precision = f"{float(row['precision']):.3f}" if row['precision'] else '—'
    f1 = f"{float(row['f1']):.3f}" if row['f1'] else '—'
    text += f"| {row['scenario']} | {row['component']} | {row['method']} | {precision} | {f1} |\n"
report=p/'report.md';original=report.read_text(encoding='utf8').split('## Інтерпретація за наперед заданими сценаріями')[0].rstrip();report.write_text(original+'\n\n'+text,encoding='utf8')
hashes=p/'hashes.json';h=json.loads(hashes.read_text(encoding='utf8'));h['report.md']=hashlib.sha256(report.read_bytes()).hexdigest();hashes.write_text(json.dumps(h,indent=2),encoding='utf8')
