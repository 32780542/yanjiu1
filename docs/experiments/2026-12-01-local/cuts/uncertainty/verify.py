"""Audit the certificate against complete SUMO frames and a transport-table oracle."""
import csv
from collections import Counter, defaultdict
from functools import lru_cache
import gzip
from hashlib import sha256
from io import StringIO
from itertools import combinations, product
import json
from math import floor
from pathlib import Path

from certificate import certify, full_actions


HERE = Path(__file__).resolve().parent
HELDOUT = HERE.parents[4]/'tmp/dec01-heldout'
BOUNDS = (0,2,4,8)


@lru_cache(maxsize=None)
def table_oracle(full, ego, open_lanes, mode):
    """Enumerate all integer lane-to-lane flow tables. No matching or cut formula."""
    n = sum(full)
    q,rem = divmod(n,len(open_lanes))
    allowed = ((open_lanes[:rem],) if mode=='fixed' else combinations(open_lanes,rem))
    best = None
    acts = set()
    for extra in allowed:
        target = tuple(q+(j in extra) for j in open_lanes)
        def visit(a, remaining, c, b, r, ego_acts):
            nonlocal best
            if a==len(full):
                if any(remaining):
                    return
                score = c,b,r
                if best is None or score<best:
                    best = score
                    acts.clear()
                if score==best:
                    acts.update(ego_acts)
                return
            for prefix in product(*(range(min(k,full[a])+1) for k in remaining[:-1])):
                last = full[a]-sum(prefix)
                if not 0<=last<=remaining[-1]:
                    continue
                row = (*prefix,last)
                ds = [abs(a-j) for count,j in zip(row,open_lanes) if count]
                cost = c+sum(count*abs(a-j) for count,j in zip(row,open_lanes))
                if best is not None and cost>best[0]:
                    continue
                moves = {(j>a)-(j<a) for count,j in zip(row,open_lanes) if count} if a==ego else ego_acts
                visit(a+1, tuple(v-count for v,count in zip(remaining,row)), cost,
                      max(b,max(ds,default=0)), r+sum(count for count,j in zip(row,open_lanes)
                                                       if abs(j-a)>=2),moves)
        visit(0,target,0,0,0,set())
    return tuple(sorted(acts))


def get_views(folder):
    result = json.loads((folder/'result.json').read_bytes())
    cohort = set(result['entered'])
    wants = defaultdict(list)
    for name, stage in (('first_closure','contract'),('first_opening','expand')):
        for i, point in result[name].items():
            wants[round(point['t']*10)].append((i,stage))
    by_tick = defaultdict(dict)
    prev = {}
    with gzip.open(folder/'samples.csv.gz','rt',encoding='utf8') as f:
        for row in csv.DictReader(f):
            car = row['id']
            z = float(row['y'])/3.3
            lane = prev.get(car,int(row['lane'])) if abs(z-round(z))<1e-6 else floor(z)
            prev[car]=lane
            tick=round(float(row['t'])*10)
            if tick in wants:
                by_tick[tick][car]=(float(row['x']),lane)
    for t,rows in wants.items():
        frame=by_tick[t]
        for i,stage in rows:
            if set(frame)!=cohort:
                yield None
                continue
            x,ego = frame[i]
            near = tuple(lane for pos,lane in frame.values() if -100<=pos-x<=200)
            full = tuple(sum(lane==k for _,lane in frame.values()) for k in range(3))
            seen = tuple(near.count(k) for k in range(3))
            yield dict(run=folder.name,stage=stage,t=t/10,ego_x=x,ego=ego,
                       seen=seen,full=full,hidden=sum(full)-sum(seen))


def main():
    counts=defaultdict(Counter)
    witnesses={}
    missing=views=0
    hist=Counter()
    source_hashes={}
    extracted=[]
    folders=sorted(HELDOUT.glob('n*_geometry'))
    assert len(folders)==64
    for folder in folders:
        source_hashes[folder.name]={f:sha256((folder/f).read_bytes()).hexdigest()
                                   for f in ('result.json','samples.csv.gz')}
        for view in get_views(folder):
            if view is None:
                missing+=1
                continue
            extracted.append(view)
            views+=1
            hist[view['hidden']]+=1
            stage=view['stage']
            open_order=(0,1) if stage=='contract' else (0,2,1)
            for mode in ('fixed','free'):
                actual = table_oracle(view['full'],view['ego'],open_order,mode)
                assert full_actions(view['full'],view['ego'],open_order,mode)==actual
                for h in BOUNDS:
                    acc=counts[stage,mode,h]
                    acc['views']+=1
                    if view['hidden']>h:
                        acc['bound_exceeded']+=1
                        witnesses.setdefault('outside_assumption',dict(view,H=h,rule=mode))
                        continue
                    cert=certify(view['seen'],view['ego'],open_order,h,mode=mode)
                    assert set(cert.common)<=set(actual)<=set(cert.possible)
                    assert cert.forced is None or actual==(cert.forced,)
                    acc['covered']+=1
                    if cert.forced is not None:
                        kind='forced'
                    elif cert.common:
                        kind='common_only'
                    else:
                        kind='conflict'
                    acc[kind]+=1
                    if h>0 and view['hidden']>0:
                        witnesses.setdefault(kind,dict(view,H=h,rule=mode,actual=actual,
                            common=cert.common,possible=cert.possible,forced=cert.forced,
                            intersection_witnesses=cert.witnesses))
    fields=('stage','rule','H','views','bound_exceeded','covered','forced','common_only','conflict')
    with (HERE/'coverage.csv').open('w',newline='',encoding='utf8') as f:
        writer=csv.DictWriter(f,fieldnames=fields)
        writer.writeheader()
        for key,acc in sorted(counts.items()):
            writer.writerow(dict(zip(fields[:3],key))|{k:acc[k] for k in fields[3:]})
    example=extracted[0]
    unknown=certify(example['seen'],example['ego'],(0,1),None)
    assert unknown.common is None and unknown.world_count==0
    witnesses['unknown_bound']=dict(example,H=None,common=unknown.common,forced=unknown.forced)
    stream=StringIO()
    writer=csv.DictWriter(stream,fieldnames=list(extracted[0]))
    writer.writeheader()
    for v in extracted:
        writer.writerow(v|{k:'/'.join(map(str,v[k])) for k in ('seen','full')})
    (HERE/'preview_views.csv.gz').write_bytes(gzip.compress(stream.getvalue().encode(),mtime=0))
    (HERE/'trajectory_hashes.json').write_text(json.dumps(source_hashes,indent=2)+'\n',encoding='utf8')
    doc=dict(runs=len(folders),views=views,discarded_incomplete=missing,
             hidden_histogram=dict(sorted(hist.items())),witnesses=witnesses)
    (HERE/'witnesses.json').write_text(json.dumps(doc,indent=2)+'\n',encoding='utf8')
    print(json.dumps({k:v for k,v in doc.items() if k!='witnesses'}))


if __name__=='__main__':
    main()
