"""Check compact evidence for every case and reconstruct 30s independent physical samples."""
import argparse
import csv
import gzip
import hashlib
from io import StringIO
from itertools import groupby
import json
from pathlib import Path
from zipfile import ZipFile
from long_runs import HERE,MODES,fingerprints,short


def rows(z,path):
    return list(csv.DictReader(StringIO(gzip.decompress(z.read(path)).decode())))


def stable(f,keys,edge,n):
    if len(keys)!=6 or any(k not in f or f[k][0]!=edge for k in keys):
        return False
    selected=[f[k] for k in keys]
    xs=[c[1] for c in selected]
    lo,hi=min(xs)+1e-6,max(xs)-1e-6
    if any(k not in keys and lo<c[1]<hi for k,c in f.items()):
        return False
    speeds=[c[3] for c in selected]
    if max(speeds)-min(speeds)>1 or any(abs(y-(j+.5)*3.3)>.1 for _,x,y,v,j in selected):
        return False
    by_lane=[[c[1] for c in selected if c[4]==j] for j in range(n)]
    if any(len(col)!=6//n for col in by_lane):
        return False
    d=5.5+.85*sum(speeds)/6
    for phase in range(2 if n==2 else 1):
        offsets=[x+d*(i+.5*((j+phase)%2)) for j,col in enumerate(by_lane) for i,x in enumerate(sorted(col,reverse=True))]
        if max(abs(x-sum(offsets)/6) for x in offsets)<=2.:
            return True
    return False


def excerpt(z,path,successes):
    frames={}
    trace=gzip.decompress(z.read(path)).decode()
    for timestamp,block in groupby(csv.DictReader(StringIO(trace)),key=lambda r:r['t']):
        frames[round(10*float(timestamp))]={r['id']:(r['edge'],float(r['x']),float(r['y']),float(r['speed']),int(r['lane'])) for r in block}
    expected={(r['section'],r['anchor'],round(10*float(r['t_s'])),tuple(r['ids'].split())) for r in successes
              if 300<=float(r['t_s'])<=330}
    observed=set();tested=0
    for t in range(3000,3301):
        if t not in frames or t-1 not in frames:
            continue
        f=frames[t];prev=frames[t-1]
        order=sorted(f,key=lambda k:(-f[k][1],f[k][4],f[k][2],f[k][3]))
        for idx,k in enumerate(order):
            if k not in prev:
                continue
            for section,x,edge,lanes in [('up',1245,'up',3),('neck',2045,'neck',2),('out',3120,'out',3)]:
                if prev[k][1]<x<=f[k][1]:
                    tested+=1
                    members=tuple(order[idx:idx+6])
                    if all(stable(frames.get(i,{}),members,edge,lanes) for i in range(t-10,t+1)):
                        observed.add((section,k,t,members))
    assert observed==expected,(path,expected-observed,observed-expected)
    return tested,len(expected)


def audit(data):
    cases=list(csv.DictReader((data/'cases.csv').open(encoding='utf8')))
    index={(r['flow'],r['seed'],r['mode']):r for r in cases}
    assert len(index)==len(cases)
    manifest=json.loads((data/'frozen.json').read_bytes())
    assert manifest['sources']==fingerprints()
    complete=json.loads((data/'completion.json').read_bytes())['completed']
    assert len(cases)==len(complete)*len(MODES)
    tapes={}
    for group in complete:
        flow,seed=group['flow'],group['seed']
        tape=short.runtime.n.arrival_tape(seed,flow,manifest['duration_s'],lanes=3)
        encoded=json.dumps(tape,ensure_ascii=False,allow_nan=False,indent=2)+'\n'
        digests={hashlib.sha256(encoded.replace('\n',sep).encode()).hexdigest() for sep in ('\r\n','\n')}
        assert index[str(flow),str(seed),MODES[0]]['hash'] in digests
        assert len(tape)==group['requested_each']
        tapes[str(flow),str(seed)]=tape
    for seed in {seed for _,seed in tapes}:
        by_flow=sorted((int(flow),tape) for (flow,s),tape in tapes.items() if s==seed)
        for (_,low),(_,high) in zip(by_flow,by_flow[1:]):
            low_ids={r['vehicle_id'] for r in low}
            assert low==[r for r in high if r['vehicle_id'] in low_ids]
    sampled=hits=frames=0
    with ZipFile(data/'evidence.zip') as z:
        assert z.testzip() is None
        for (flow,seed,mode),record in index.items():
            path=short.name(int(flow),int(seed),mode)+'/'
            raw=json.loads(z.read(path+'case.json'))
            assert raw['hash']==record['hash']
            assert all(index[flow,seed,m]['hash']==raw['hash'] for m in MODES)
            cars=rows(z,path+'vehicles.csv.gz')
            assert len(cars)==len({r['id'] for r in cars})==int(record['requested'])
            assert [(r['id'],float(r['scheduled_s']),int(r['requested_lane'])) for r in cars]==[
                   (r['vehicle_id'],r['requested_s'],r['lane']) for r in tapes[flow,seed]]
            assert sum(r['entered_s']!='' for r in cars)==int(record['entered'])
            assert sum(r['arrived_s']!='' for r in cars)==int(record['arrived'])
            assert sum(int(r[s+'_crossings']) for r in cars for s in ('up','neck','out','after'))==int(record['all_crossings'])
            for s in ('neck','out'):
                counts=[int(r[s+'_crossings']) for r in cars if r['entered_s']]
                assert max(counts,default=0)==int(record[s+'_indiv_max'])
                assert sum(int(r[s+'_opposites'])>0 for r in cars)==int(record[s+'_reversal_vehicles'])
            groups=rows(z,path+'cohorts.csv.gz')
            for kind,prefix in [('request','req'),('natural_upstream','nat')]:
                up=[r for r in groups if r['kind']==kind and r['up_stable']=='1']
                assert len(up)==int(record[prefix+'_formed'])
                assert sum(r['neck_stable']=='1' and r['out_stable']=='1' for r in up)==int(record[prefix+'_both'])
            wins=rows(z,path+'natural_good.csv.gz')
            for s in ('up','neck','out'):
                selected=[r for r in wins if r['section']==s]
                assert len(selected)==int(record[s+'_good_windows'])
                assert len({k for r in selected for k in r['ids'].split()})==int(record[s+'_covered_vehicles'])
            frames+=int(record['frames'])
            if path+'observed_299_330.csv.gz' in z.namelist():
                n,m=excerpt(z,path+'observed_299_330.csv.gz',wins)
                sampled+=n;hits+=m
    print(len(cases),'case summaries;',frames,'physical vehicle-frames;',sampled,
          'anchor decisions independently reconstructed from clips;',hits,'positive')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('data',type=Path,nargs='?',default=HERE/'data')
    audit(p.parse_args().data)
