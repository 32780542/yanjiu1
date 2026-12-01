"""Independent checks of all representative fixed tags and current local windows."""
from collections import defaultdict
import csv
import gzip
from io import StringIO
from itertools import groupby
import json
from pathlib import Path
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
POINTS={'up':(1245,'up',3),'neck':(2045,'neck',2),'out':(3120,'out',3)}


def table(path):
    with gzip.open(path,'rt') as f:
        return list(csv.DictReader(f))


def good(frame,keys,edge,n):
    if len(keys)!=6 or any(k not in frame or frame[k][3]!=edge for k in keys):
        return False
    captured=[frame[k] for k in keys]
    chosen=set(keys)
    first=min(c[0] for c in captured);last=max(c[0] for c in captured)
    if any(first+1e-6<c[0]<last-1e-6 for k,c in frame.items() if k not in chosen):
        return False
    cols=[[c for c in captured if c[4]==j] for j in range(n)]
    if not all(len(col)==6//n for col in cols):
        return False
    speeds=[c[2] for c in captured]
    if max(speeds)-min(speeds)>1 or max(abs(c[1]-(c[4]+.5)*3.3) for c in captured)>.1:
        return False
    d=5.5+.85*sum(speeds)/6
    for leaders in (0,1) if n==2 else (0,):
        offsets=[(c[0],d*(rank+.5*((j+leaders)%2))) for j,col in enumerate(cols)
                 for rank,c in enumerate(sorted(col,key=lambda x:-x[0]))]
        intercept=(sum(x for x,_ in offsets)+sum(h for _,h in offsets))/6
        if max(abs(x-(intercept-h)) for x,h in offsets)<=2:
            return True
    return False


def verify(path):
    windows=table(path/'windows.csv.gz')
    cohorts=table(path/'cohorts.csv.gz')
    checked=0
    with ZipFile(path/'representatives.zip') as z:
        assert z.testzip() is None
        for mode in ('baseline','geometry'):
            prefix=f'f1750_s120127_{mode}/'
            trace=gzip.decompress(z.read(prefix+'samples.csv.gz')).decode()
            frames={};passages=defaultdict(dict)
            for time,rows in groupby(csv.DictReader(StringIO(trace)),key=lambda r:r['t']):
                t=round(10*float(time))
                f={r['id']:(float(r['x']),float(r['y']),float(r['speed']),r['edge'],int(r['lane'])) for r in rows}
                frames[t]=f
                for j,(x,_,_) in POINTS.items():
                    for k,c in f.items():
                        if c[0]>=x:
                            passages[j].setdefault(k,t)
            select=lambda r:(r['mode'],r['flow'],r['seed'])==(mode,'1750','120127')
            def verify_one(kids,t,j):
                _,edge,n=POINTS[j]
                return int(all(good(frames.get(i,{}),kids,edge,n) for i in range(t-10,t+1)))
            for row in filter(select,windows):
                j=row['section'];leader=row['anchor'];kids=row['ids'].split()
                t=passages[j][leader]
                assert round(10*float(row['t_s']))==t
                f=frames[t]
                order=sorted(f,key=lambda k:(-f[k][0],f[k][4],f[k][1],f[k][2]))
                start=order.index(leader)
                assert order[start:start+6]==kids and int(row['stable'])==verify_one(kids,t,j)
                checked+=1
            for row in filter(select,cohorts):
                for j in POINTS:
                    if row[j+'_t_s']:
                        kids=row['ids'].split()
                        t=round(10*float(row[j+'_t_s']))
                        assert int(row[j+'_stable'])==verify_one(kids,t,j)
                        checked+=1
    print(checked,'independently reconstructed identity/window decisions across the two retained full runs')


if __name__=='__main__':
    verify(HERE/'data')
