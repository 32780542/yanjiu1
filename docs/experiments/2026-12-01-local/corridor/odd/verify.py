"""Read the odd cohort archive without importing the simulator or its solver."""
import csv
from functools import lru_cache
import gzip
from io import StringIO
import json
from math import floor
from pathlib import Path
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent


@lru_cache(maxsize=1000)
def optimum(sources,target):
    @lru_cache(None)
    def visit(counts,peak):
        if not sum(counts):
            return 0,peak,0
        source=sources[len(sources)-sum(counts)]
        choices=[]
        for i,count in enumerate(counts):
            if count:
                remain=list(counts)
                remain[i]-=1
                dist=abs(source-i)
                total,maximum,repeats=visit(tuple(remain),max(peak,dist))
                choices.append((total+dist,maximum,repeats+int(dist>=2)))
        return min(choices)
    return visit(target,0)


def verify():
    with (HERE/'stages.csv').open() as f:
        rows=list(csv.DictReader(f))
    frames=0
    with ZipFile(HERE/'odd_runs.zip') as z:
        assert z.testzip() is None
        for path in (p for p in z.namelist() if p.endswith('/result.json')):
            name=path.split('/')[0]
            size,side,seed,mode=name.split('_',3)
            d=json.loads(z.read(path))
            n=int(size[1:])
            assert set(d['entered'].values())=={.1} and len(d['arrived'])==n
            assert len(d['connectors'])==2*n and not d['collisions'] and not d['teleports']
            scope=[r for r in rows if (r['n'],r['side'],r['seed'],r['mode'])==(str(n),side,seed,mode)]
            prev={}
            crossings=[]
            stream=StringIO(gzip.decompress(z.read(name+'/samples.csv.gz')).decode())
            for r in csv.DictReader(stream):
                frames+=1
                k=r['id']
                lane=float(r['y'])/3.3
                j=prev.get(k,int(r['lane'])) if abs(lane-round(lane))<1e-6 else floor(lane)
                if k in prev and prev[k]!=j:
                    crossings.append((float(r['t']),k,abs(j-prev[k])))
                prev[k]=j
            for a,b,stage in [('initial','upstream','form'),('upstream','middle','contract'),
                              ('middle','expanded','expand')]:
                r=next(row for row in scope if row['stage']==stage)
                start,end=d['snapshots'][a],d['snapshots'][b]
                src=tuple(sorted(c['lane'] for c in start['cars'].values()))
                for key,metrics in json.loads(r['per_target']).items():
                    assert tuple(metrics)==optimum(src,tuple(map(int,key.split('/'))))
                counts=dict.fromkeys(sorted(d['entered']),0)
                for t,k,delta in crossings:
                    if start['t']<t<=end['t']:
                        counts[k]+=delta
                assert tuple(counts.values())==tuple(map(int,r['by_car'].split('/')))
    assert len(rows)==108 and len({row['hash'] for row in rows})==12
    print(f'36 runs, 108 stages, 12 paired tapes, {frames} vehicle-frames')


if __name__=='__main__':
    verify()
