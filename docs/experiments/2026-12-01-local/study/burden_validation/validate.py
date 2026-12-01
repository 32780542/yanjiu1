"""Resumable paired SUMO runs and independent physical reconstruction."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import redirect_stdout
import csv
from datetime import datetime, timezone
import gzip
from hashlib import sha256
from io import BytesIO, StringIO, TextIOWrapper
from itertools import product
import json
from math import floor
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
STUDY = HERE.parents[1]
REPO = STUDY.parents[2]
TMP = REPO/'tmp'
WORK = TMP/'dec01-burden'
RECORDS = HERE/'records'
CORRIDOR = STUDY/'corridor'
sys.path[:0]=list(map(str,(STUDY,CORRIDOR,CORRIDOR/'cropped',CORRIDOR/'visible_slots')))
from prospective import tape_for, dependency_hashes

MODES=('baseline','geometry','preview','cropped','visible')
JOBS=tuple(product(range(220101,220133),(6,12,18,24),(24,40),MODES))
SPECS=(('form','upstream',3,'up'),('contract','middle',2,'neck'),('expand','expanded',3,'out'))


def record_path(job):
    seed,n,d,mode=job
    return RECORDS/f'{seed}_{n}_{d}_{mode}.json.gz'


def fingerprints():
    paths=('prospective.py','corridor/cropped/crop_policy.py','corridor/visible_slots/visible_policy.py')
    return dependency_hashes(('preview',))|{name:sha256((STUDY/name).read_bytes()).hexdigest() for name in paths}


def frame_ok(frame,n,lanes,edge):
    if len(frame)!=n or any(c[0]!=edge for c in frame.values()):
        return False
    cols=[sorted((c[1] for c in frame.values() if c[4]==j),reverse=True) for j in range(lanes)]
    if any(len(col)!=n//lanes for col in cols):
        return False
    velocities=[c[3] for c in frame.values()]
    if max(velocities)-min(velocities)>1 or any(abs(c[2]-(c[4]+.5)*3.3)>.1 for c in frame.values()):
        return False
    spacing=5.5+.85*sum(velocities)/n
    for phase in range(2 if lanes==2 else 1):
        aligned=[x+spacing*(rank+.5*((j+phase)%2)) for j,col in enumerate(cols) for rank,x in enumerate(col)]
        center=sum(aligned)/n
        if max(abs(x-center) for x in aligned)<=2:
            return True
    return False


def check(job, result, input_bytes, samples):
    seed,n,d,mode=job
    tape=tape_for(n,d,seed)
    assert json.loads(input_bytes)==tape
    assert (digest:=sha256(input_bytes).hexdigest())==result['input_sha256']
    ids=tuple(sorted(r['vehicle_id'] for r in tape))
    snaps=result['snapshots']
    ticks={name:round(s['t']*10) for name,s in snaps.items()}
    wanted={tt for t in ticks.values() for tt in range(t-10,t+1)}
    frames=defaultdict(dict)
    prev={}
    events=[]
    first=[]
    rows=0
    for rr in csv.DictReader(samples):
        t=round(float(rr['t'])*10)
        key,y=rr['id'],float(rr['y'])
        z=y/3.3
        lane=prev.get(key,int(rr['lane'])) if abs(z-round(z))<1e-6 else floor(z)
        if key in prev and prev[key]!=lane:
            events.append((t,key,prev[key],lane))
        prev[key]=lane
        if t==1:
            first.append(tuple(rr[k] for k in ('id','edge','x','y','lane','speed')))
        if t in wanted:
            frames[t][key]=(rr['edge'],float(rr['x']),y,float(rr['speed']),lane)
        rows+=1
    original=[(round(e['t']*10),e['id'],e['old'],e['new']) for e in result['crossings']]
    assert sorted(events)==sorted(original)
    assert len(first)==n and {l[0] for l in first}==set(ids)
    metrics=dict(seed=seed,size=n,spacing=d,mode=mode,initial=n,input_sha=digest,
                 first_frame=sha256(repr(sorted(first)).encode('ascii')).hexdigest(),
                 samples=rows,arrived=len(result['arrived']),collided=len(result['collisions']),
                 teleported=len(result['teleports']),all_moves=len(events))
    def interval(start,end):
        counts=dict.fromkeys(ids,0)
        for t,i,a,b in events:
            if start<t<=end:
                counts[i]+=abs(a-b)
        return tuple(counts.values())
    vectors={}
    previous='initial'
    for stage,name,lanes,edge in SPECS:
        s=snaps.get(name)
        stable=bool(s and all(frame_ok(frames[tt],n,lanes,edge) for tt in range(ticks[name]-10,ticks[name]+1)))
        assert stable==bool(s and s['preceding_good_seconds']>=1 and s['geometry']['instant_good']), (job,stage,stable)
        metrics[stage]=stable
        metrics[stage+'_ever']=stage in result['first_1s_shape']
        counts=tuple(sum(c[4]==i for c in frames[ticks[name]].values()) for i in range(3)) if s else ()
        if s:
            assert counts==tuple(s['geometry']['counts']), (job,stage,counts,s['geometry']['counts'])
        metrics[stage+'_balanced']=counts==tuple([n//lanes]*lanes+[0]*(3-lanes))
        metrics[stage+'_lanes']='/'.join(map(str,counts))
        if name in ticks and previous in ticks:
            v=interval(ticks[previous],ticks[name])
            p=result['phases'][stage]
            assert v==tuple(p['by_car'][i] for i in ids)
            assert (sum(v),max(v),sum(k>=2 for k in v))==(p['actual'],p['actual_max'],p['actual_repeaters'])
            vectors[stage]=v
            metrics.update({stage+'_moves':sum(v),stage+'_max':max(v),stage+'_repeated':sum(k>=2 for k in v),
                            stage+'_min':p['required_min']})
        else:
            metrics.update({stage+suf:None for suf in ('_moves','_max','_repeated','_min')})
        previous=name
    metrics['complete']=all(s in ticks for s in ('upstream','middle','expanded'))
    metrics['balanced']=all(metrics[s+'_balanced'] for s,*_ in SPECS)
    metrics['strict']=all(metrics[s] for s,*_ in SPECS)
    metrics.update(C=None,B=None,R=None,cross_stage=None,cross_stage_only=None,within_both=None,
                   within_either=None,hit=False,post=None)
    if metrics['complete']:
        a,b=vectors['contract'],vectors['expand']
        roll=[i+j for i,j in zip(a,b)]
        r=sum(k>=2 for k in roll)
        intra=sum(max(i,j)>=2 for i,j in zip(a,b))
        between_only=sum(i==j==1 for i,j in zip(a,b))
        assert r==intra+between_only
        stats=(sum(roll),max(roll),r)
        metrics.update(C=stats[0],B=stats[1],R=r,cross_stage=sum(i>0 and j>0 for i,j in zip(a,b)),
                       cross_stage_only=between_only,within_both=sum(i>=2 and j>=2 for i,j in zip(a,b)),
                       within_either=intra,hit=metrics['strict'] and metrics['balanced'] and stats==(n,2,n//6),
                       post=sum(interval(ticks['expanded'],10**9)))
        if metrics['balanced']:
            assert stats>=(n,2,n//6)
    return dict(metrics=metrics,ids=ids,vectors=vectors,ticks=ticks,events=events)


def prior(job):
    seed,n,d,mode=job
    dirname={'cropped':'dec01-cropped-prospective','visible':'dec01-visible-prospective'}.get(mode,'dec01-prospective')
    path=TMP/dirname/f'{seed}_{n}_{d}.json'
    if path.exists():
        data=json.loads(path.read_bytes())
        return next(r for r in data if r['mode']==mode) if isinstance(data,list) else data


def compare_prior(job,data):
    old=prior(job)
    if not old:
        return False
    rec=data['metrics']
    for k,v in old.items():
        if k in rec:
            assert rec[k]==v,(job,k,rec[k],v)
    return True


def work(job):
    seed,n,d,mode=job
    path=record_path(job)
    archive=TMP/'dec01-prospective'/f'sample_{n}_{d}_{mode}.zip'
    if seed==220101 and mode in ('baseline','geometry','preview') and archive.exists():
        with ZipFile(archive) as z:
            with gzip.open(BytesIO(z.read('samples.csv.gz')),'rt') as stream:
                data=check(job,json.loads(z.read('result.json')),z.read('input.json'),stream)
        origin='archive'
    else:
        import run as engine
        from policy import matched
        from crop_policy import decide as cropped
        from visible_policy import decide as visible
        engine.matched={'cropped':cropped,'visible':visible}.get(mode,matched)
        engine.demand=lambda case,chosen_seed:tape_for(n,d,seed)
        with TemporaryDirectory(dir=WORK,prefix='physical_') as scratch, open(os.devnull,'w') as log:
            folder=Path(scratch)/'run'
            with redirect_stdout(log):
                result=engine.run('visible_slots' if mode=='visible' else mode,
                                  'holdout' if mode in ('cropped','visible') else 'unbalanced',seed,folder)
            with gzip.open(folder/'samples.csv.gz','rt') as stream:
                data=check(job,result,(folder/'input.json').read_bytes(),stream)
        origin='simulation'
    data['origin']=origin
    data['prior_checked_at_write']=compare_prior(job,data)
    temp=path.with_suffix('.partial')
    temp.write_bytes(gzip.compress(json.dumps(data,separators=(',',':')).encode(),mtime=0))
    temp.replace(path)
    return job


def collect():
    pairs=defaultdict(set)
    rows=[]
    checked=0
    for job in JOBS:
        path=record_path(job)
        if not path.exists():
            continue
        data=json.loads(gzip.decompress(path.read_bytes()))
        r=data['metrics']
        checked+=compare_prior(job,data)
        pairs[job[:3]].add((r['first_frame'],r['input_sha']))
        rows.append(r)
    assert all(len(group)==1 for group in pairs.values())
    if rows:
        with (HERE/'cases.csv').open('w',encoding='utf8',newline='') as f:
            w=csv.DictWriter(f,rows[0]);w.writeheader();w.writerows(rows)
    print('completed',len(rows),'of',len(JOBS),'with original comparator',checked,flush=True)
    return rows


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collect',action='store_true')
    args=parser.parse_args()
    if args.collect:
        collect()
        return
    WORK.mkdir(exist_ok=True,parents=True)
    RECORDS.mkdir(exist_ok=True)
    frozen=HERE/'frozen.json'
    stamp=dict(inputs='prospective.tape_for',seeds=[220101,220132],modes=MODES,
               dependencies=fingerprints(),protocol_sha256=sha256((HERE/'protocol.md').read_bytes()).hexdigest())
    if frozen.exists():
        assert json.loads(frozen.read_bytes())==json.loads(json.dumps(stamp))
    else:
        frozen.write_text(json.dumps(stamp,indent=2),encoding='utf8')
    missing=[j for j in JOBS if not record_path(j).exists()]
    count=len(JOBS)-len(missing)
    with ProcessPoolExecutor(max_workers=2) as pool:
        for job in pool.map(work,missing,chunksize=1):
            count+=1
            if count%10==0:
                print(datetime.now(timezone.utc).isoformat(),count,'/',len(JOBS),job,flush=True)
            if count%40==0:
                assert fingerprints()==stamp['dependencies']
    assert fingerprints()==stamp['dependencies']
    assert len(collect())==len(JOBS)


if __name__=='__main__':
    main()
