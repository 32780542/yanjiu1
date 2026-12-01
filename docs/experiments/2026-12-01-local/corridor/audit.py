"""Recompute six-car optima, stability and actual line crossings from archived data."""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
from io import StringIO
from itertools import permutations
import json
from math import floor
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent


def pack(folder,output):
    results = sorted(folder.glob('*/result.json'))
    assert len(results)==60
    with ZipFile(output,'x',compression=ZIP_DEFLATED,compresslevel=7) as z:
        for f in results:
            for name in ('result.json','samples.csv.gz','input.json','native.rou.xml','sumo.log'):
                z.write(f.parent/name,f.parent.name+'/'+name)
        for name in ('nodes.xml','edges.xml','connections.xml','corridor.net.xml'):
            z.write(results[0].parent/name,'road/'+name)


def shape(frame,n):
    if len(frame)!=6 or len({c['edge'] for c in frame.values()})!=1:
        return False
    cols = [sorted((c['x'] for c in frame.values() if c['idx']==j),reverse=True) for j in range(n)]
    if [len(v) for v in cols] != [6//n]*n:
        return False
    speeds = [c['v'] for c in frame.values()]
    d = 5.5+.85*sum(speeds)/6
    errors=[]
    for offset in range(2 if n==2 else 1):
        aligned = [x+d*(i+.5*((lane+offset)%2)) for lane, col in enumerate(cols) for i,x in enumerate(col)]
        errors.append(max(abs(x-sum(aligned)/6) for x in aligned))
    lat = max(abs(c['y']-3.3*(c['idx']+.5)) for c in frame.values())
    return min(errors)<=2 and max(speeds)-min(speeds)<=1 and lat<=.1


def audit(archive):
    pairs = defaultdict(set)
    totals = Counter()
    with ZipFile(archive) as z:
        assert z.testzip() is None
        for path in sorted(k for k in z.namelist() if k.endswith('/result.json')):
            base = path.removesuffix('result.json')
            d = json.loads(z.read(path))
            input_hash = hashlib.sha256(z.read(base+'input.json')).hexdigest()
            assert input_hash == d['input_sha256']
            pairs[d['case'],d['seed']].add(input_hash)
            totals['runs']+=1
            assert set(d['entered'].values())=={.1} and len(d['arrived'])==6
            assert len(d['connectors'])==12 and not d['collisions'] and not d['teleports']
            assert max(d['max_world_vs_lane_m']) < 1e-5
            # Every true road-boundary crossing happens on a retained lane.
            assert all(c['old_lane']==c['new_lane'] for c in d['connectors'])
            assert all(abs(c['dy'])<.331 and 0<c['dx']<3.331 for c in d['connectors'])
            assert set(c['id'] for c in d['connectors'])==set(d['entered'])
            line_crossings, prev, frames = [],{},defaultdict(dict)
            stream = StringIO(gzip.decompress(z.read(base+'samples.csv.gz')).decode())
            for row in csv.DictReader(stream):
                k,t,y=row['id'],float(row['t']),float(row['y'])
                zlane=y/3.3
                if abs(zlane-round(zlane))<1e-6:
                    lane=prev.get(k,int(row['lane']))
                else:
                    lane=floor(zlane)
                if k in prev and prev[k]!=lane:
                    line_crossings.append((t,k,prev[k],lane))
                prev[k]=lane
                frames[round(10*t)][k]=dict(x=float(row['x']),y=y,v=float(row['speed']),idx=lane,edge=row['edge'])
                totals['vehicle_samples']+=1
            expected = sorted((c['t'],c['id'],c['old'],c['new']) for c in d['crossings'])
            assert sorted(line_crossings)==expected,base
            totals['physical_crossings']+=len(expected)
            for a,b,label,n in [('initial','upstream','form',3),('upstream','middle','contract',2),
                                ('middle','expanded','expand',3)]:
                if label not in d['phases']:
                    continue
                start,end=d['snapshots'][a],d['snapshots'][b]
                ids=sorted(d['entered'])
                tick=round(10*end['t'])
                stable=all(shape(frames[i],n) for i in range(tick-10,tick+1))
                reported=end['preceding_good_seconds']>=1 and end['geometry']['instant_good']
                assert stable==reported,(base,label)
                costs=Counter()
                for t,k,lane,dest in line_crossings:
                    if start['t']<t<=end['t']:
                        costs[k]+=abs(lane-dest)
                phase=d['phases'][label]
                assert [costs[k] for k in ids]==[phase['by_car'][k] for k in ids]
                source=[start['cars'][k]['lane'] for k in ids]
                target=tuple(i for i in range(n) for _ in range(6//n))
                def metric(perm):
                    ds=[abs(x-y) for x,y in zip(source,perm)]
                    return sum(ds),max(ds),sum(v>=2 for v in ds)
                optimum=min(map(metric,set(permutations(target))))
                assert optimum==(phase['required_min'],phase['required_min_max'],phase['required_min_repeaters'])
                totals['stages']+=1
    assert totals['runs']==60 and totals['stages']==156 and len(pairs)==15 and all(len(v)==1 for v in pairs.values())
    return dict(totals)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive',type=Path,nargs='?',default=HERE/'data'/'raw.zip')
    p.add_argument('--pack',type=Path,help='pack a fresh ZIP from a completed six-car matrix first')
    args=p.parse_args()
    if args.pack:
        pack(args.pack,args.archive)
    print(json.dumps(audit(args.archive),indent=2))
