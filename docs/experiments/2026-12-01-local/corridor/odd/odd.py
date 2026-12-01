"""Physical odd-tail comparisons, isolated from the frozen corridor controls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
from itertools import product
import json
from pathlib import Path
from random import Random
import subprocess
import sys
from zipfile import ZipFile,ZIP_DEFLATED

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import run as corridor
from lane_assignment import solve_lanes
from odd_policy import allowable,decide,phases

SIZES=(5,7,11)
SEEDS=(61,83)
MODES=('frozen','fixed_phase','flexible')


def tape(size,side,seed):
    rng=Random(seed)
    q,rem=divmod(size,3)
    # The sides are exact physical mirrors under the same seed. The ending
    # lane remains lane 2 for both, so the two geometries are distinct.
    counts=(q,q+1,q+1) if rem==2 else (q,q,q+1)
    rows=[]
    for lane,count in enumerate(counts):
        for rank in range(count):
            physical_lane=lane if side=='L' else 2-lane
            rows.append(dict(vehicle_id=f'c{len(rows):02d}',lane=physical_lane,
                             x=round(220-28*rank-14*(lane==1)+rng.uniform(-2.,2.),5),
                             speed=round(rng.uniform(27.,28.5),5),requested_s=0.))
    return sorted(rows,key=lambda row:-row['x'])


def simulate(size,side,seed,mode,out):
    inputs=tape(size,side,seed)
    corridor.demand=lambda name,number:inputs
    if mode!='frozen':
        corridor.matched=lambda ego,rows,own,road,**kw:decide(ego,rows,own,road,mirror=mode=='flexible')
    corridor.run('geometry',f'odd{size}_{side}',seed,out)


def check_frame(frame,n,lanes):
    counts=tuple(sum(c['lane']==j for c in frame.values()) for j in range(lanes))
    if len(frame)!=n or counts not in allowable(n,lanes) or len({c['edge'] for c in frame.values()})!=1:
        return False,None
    d=5.5+.85*sum(c['v'] for c in frame.values())/n
    errors=[]
    for phase in phases(counts):
        origins=[]
        for j in range(lanes):
            col=sorted((c['x'] for c in frame.values() if c['lane']==j),reverse=True)
            origins.extend(x+d*(i+phase[j]) for i,x in enumerate(col))
        errors.append(max(abs(x-sum(origins)/n) for x in origins))
    spread=max(c['v'] for c in frame.values())-min(c['v'] for c in frame.values())
    lat=max(abs(c['y']-3.3*(c['lane']+.5)) for c in frame.values())
    return min(errors)<=2 and spread<=1 and lat<=.1,round(min(errors),4)


def evaluate(folder,size,side,seed,mode):
    d=json.loads((folder/'result.json').read_bytes())
    snapshots=d['snapshots']
    frames={}
    required={i for s in snapshots.values() for i in range(round(s['t']*10)-10,round(s['t']*10)+1)}
    with gzip.open(folder/'samples.csv.gz','rt') as f:
        for row in csv.DictReader(f):
            i=round(float(row['t'])*10)
            if i in required:
                frames.setdefault(i,{})[row['id']]=dict(x=float(row['x']),y=float(row['y']),
                    v=float(row['speed']),edge=row['edge'],lane=int(row['lane']))
    records=[]
    for a,b,key,lanes in [('initial','upstream','form',3),('upstream','middle','contract',2),
                          ('middle','expanded','expand',3)]:
        record=dict(n=size,side=side,seed=seed,mode=mode,stage=key,hash=d['input_sha256'],
                    entered=len(d['entered']),arrived=len(d['arrived']),collisions=len(d['collisions']),
                    teleports=len(d['teleports']),snapshot=b in snapshots)
        if b in snapshots and a in snapshots:
            start,end=snapshots[a],snapshots[b]
            counts=tuple(end['geometry']['counts'])
            src=[c['lane'] for c in start['cars'].values()]
            optima={}
            for quota in allowable(size,lanes):
                aligned=quota+(0,)*(3-lanes)
                p=solve_lanes(src,aligned)
                optima['/'.join(map(str,aligned))]=[p.total,p.maximum,p.repeaters]
                # Independent boundary-flux count for each legal orientation.
                assert p.total==sum(abs(sum(v<=j for v in src)-sum(aligned[:j+1])) for j in range(2))
            best=min(optima.values())
            actual=d['phases'][key]
            tick=round(end['t']*10)
            stable=all(check_frame(frames.get(i,{}),size,lanes)[0] for i in range(tick-10,tick+1))
            count_string='/'.join(map(str,counts))
            record.update(start_counts='/'.join(map(str,start['geometry']['counts'])),counts=count_string,
                          legal_counts=int(count_string in optima),stable=int(stable),
                          residual_m=check_frame(frames[tick],size,lanes)[1],
                          legal_min=best[0],legal_min_max=best[1],legal_min_repeaters=best[2],
                          per_target=json.dumps(optima,separators=(',',':')),actual=actual['actual'],
                          actual_max=actual['actual_max'],actual_repeaters=actual['actual_repeaters'],
                          gap_if_legal=actual['actual']-best[0] if count_string in optima else None,
                          by_car='/'.join(str(v) for v in actual['by_car'].values()))
        records.append(record)
    return records


def one(job):
    size,side,seed,mode,root=job
    directory=root/f'n{size}_{side}_{seed}_{mode}'
    subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),str(directory),'--one',
                    str(size),side,str(seed),mode],check=True,timeout=120,capture_output=True)
    return evaluate(directory,size,side,seed,mode)


def suite(root,workers):
    root.mkdir(parents=True,exist_ok=False)
    jobs=[(*args,root) for args in product(SIZES,('L','R'),SEEDS,MODES)]
    with ThreadPoolExecutor(workers) as pool:
        rows=[row for batch in pool.map(one,jobs) for row in batch]
    with (root/'stages.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,dict.fromkeys(k for r in rows for k in r))
        w.writeheader()
        w.writerows(rows)
    with ZipFile(root/'odd_runs.zip','x',compression=ZIP_DEFLATED) as z:
        for size,side,seed,mode,_ in jobs:
            path=root/f'n{size}_{side}_{seed}_{mode}'
            for name in ('input.json','result.json','samples.csv.gz','sumo.log'):
                z.write(path/name,path.name+'/'+name)
    for size,side,seed in product(SIZES,('L','R'),SEEDS):
        assert len({r['hash'] for r in rows if (r['n'],r['side'],r['seed'])==(size,side,seed)})==1
    print(len(jobs),'runs',len(rows),'stage records')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--one',nargs=4)
    p.add_argument('--workers',type=int,default=3)
    args=p.parse_args()
    if args.one:
        size,side,seed,mode=args.one
        simulate(int(size),side,int(seed),mode,args.out)
    else:
        suite(args.out,args.workers)
