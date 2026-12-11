"""Verify saved component results and decisions using only frozen inputs."""
import argparse,gzip,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from multidimensional_comparison import calculate, METHODS

def verify(folder):
    count=0; decisions=[]
    with gzip.open(folder/'inputs.jsonl.gz','rt',encoding='utf8') as fi, gzip.open(folder/'results.jsonl.gz','rt',encoding='utf8') as fr:
        for line in fi:
            item=json.loads(line);ident={k:item[k] for k in ('scenario','seed','component')}
            for method in METHODS:
                expected=json.loads(next(fr));rows,events=calculate(item['periods'],method)
                if expected!={**ident,'method':method,'periods':rows}:raise AssertionError((ident,method))
                decisions.extend({**ident,**e} for e in events);count+=1
        if next(fr,None) is not None: raise AssertionError('extra results')
    with gzip.open(folder/'decisions.jsonl.gz','rt',encoding='utf8') as f:
        recorded=[json.loads(line) for line in f]
    if decisions!=recorded: raise AssertionError('decisions differ')
    return count,len(decisions)

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('folder',type=Path);a=p.parse_args();print('Verified series, decisions:',*verify(a.folder))
