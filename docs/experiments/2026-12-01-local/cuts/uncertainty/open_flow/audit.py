"""Independent graph and integer transport reconstruction from retained real frames."""
import argparse
from collections import Counter
from functools import lru_cache
import gzip
import json
from pathlib import Path
from study import HERE,hashes,long_runs
from tables import read


@lru_cache(maxsize=None)
def best(a,m,c,q):
    optimum=None
    possible=set()
    for source0 in range(max(0,q-m-c),min(a,q)+1):
        for source1 in range(max(0,q-source0-c),min(m,q-source0)+1):
            source2=q-source0-source1
            distances=(a-source0)+source1+c+source2
            highest=2 if source2 else int(distances>0)
            cost=distances,highest,source2
            if optimum is None or cost<optimum:
                optimum=cost
                possible.clear()
            if cost==optimum:
                if source1:
                    possible.add('to_zero')
                if m>source1:
                    possible.add('stay')
    return frozenset(possible)


def label(actions):
    if not actions: return 'none'
    if len(actions)==2: return 'both'
    return next(iter(actions))


def reachable(cars,ego):
    seen={ego};pending=[ego]
    while pending:
        x=cars[pending.pop()][2]
        for vid,c in cars.items():
            if vid not in seen and abs(x-c[2])<=50:
                pending.append(vid);seen.add(vid)
    return seen


def count(cars,ids,column=4):
    return tuple(sum(cars[vid][column]==j for vid in ids) for j in range(3))


def audit_frame(frame,r):
    cars={c[0]:c for c in frame['cars']}
    ego=frame['id'];x=cars[ego][2]
    visible={k:c for k,c in cars.items() if -100<=c[2]-x<=200}
    local,actual=reachable(visible,ego),reachable(cars,ego)
    rules=long_runs.short.runtime.rules
    tracked={k:rules.Vehicle(i,c[2],c[3],0.,c[4]) for i,(k,c) in enumerate(visible.items())}
    native=rules._local_group(tracked[ego],[v for k,v in tracked.items() if k!=ego])
    assert {v.track for v in native}=={tracked[k].track for k in local}
    arc=[cars[v][2] for v in local]
    cert=min(arc)>=x-50 and max(arc)<=x+150
    code='certified' if cert else 'whole_uncertified' if local==actual else 'omitted'
    assert code==r['coverage'] and local<=actual
    assert len(visible)==int(r['n_visible']) and len(local)==int(r['n_local']) and len(actual)==int(r['k'])
    assert count(cars,visible)==tuple(frame['logged']['visible_counts'])
    assert cars[ego][4]==int(r['ego_lane']) and frame['logged']['lane']==cars[ego][4]
    assert abs(x-frame['logged']['x'])<1e-6 and abs(frame['t_s']-frame['logged']['t'])<1e-6
    seen,full=count(cars,local),count(cars,actual)
    assert seen==tuple(map(int,r['seen'].split('/'))) and full==tuple(map(int,r['actual'].split('/')))
    lead=max(cars[k][2] for k in actual)
    phase='all_up' if all(cars[k][1]=='up' for k in actual) else 'across_open' if any(cars[k][1]=='out' for k in actual) else 'opening_visible' if lead>=2050 else 'across_drop'
    assert r['road_stage']==phase
    h=len(actual)-len(local)
    checks=0
    for pref,col in [('',4),('world_',5)]:
        seen,full=count(cars,local,col),count(cars,actual,col)
        assert seen==tuple(map(int,r[pref+'seen'].split('/'))) and full==tuple(map(int,r[pref+'actual'].split('/')))
        for c in cars.values():
            if abs(c[3]/3.3-round(c[3]/3.3))>1e-6:
                assert int(c[3]//3.3)==c[5]
        if r[pref+'eligible']!='1':
            continue
        for variant in ('fixed','mirror'):
            q=int(r[pref+variant+'_q'])
            assert label(best(*full,q))==r[pref+variant+'_actual']
            # Exhaust all lane-count completions for this retained physical observation.
            x,y,z=seen
            shared={'stay','to_zero'}
            for da in range(h+1):
                for dm in range(h+1-da):
                    dc=h-da-dm
                    shared.intersection_update(best(x+da,y+dm,z+dc,q))
                    checks+=1
            assert label(shared)==r[pref+variant+'_common']
    return checks


def audit(data):
    observations=read(data/'observations.csv.gz')
    index={(r['seed'],r['flow'],r['id']):r for r in observations}
    assert len(index)==len(observations)
    assert json.loads((data/'frozen.json').read_bytes())['sources']==hashes()
    case_rows=read(data/'by_tape.csv')
    counts=Counter((seed,flow) for seed,flow,_ in index)
    assert all(counts[r['seed'],r['flow']]==int(r['observations'])==int(r['first_closure']) for r in case_rows)
    comparable=0
    for r in observations:
        k,h=int(r['k']),int(r['hidden'])
        seen=tuple(map(int,r['seen'].split('/')));real=tuple(map(int,r['actual'].split('/')))
        assert sum(real)==k and sum(seen)==k-h and all(a<=b for a,b in zip(seen,real))
        assert (h==0)==(r['coverage']!='omitted')
        assert h==int(r['hidden_behind'])+int(r['hidden_ahead'])
        comparable+=r['eligible']=='1'
        for pref in ('','world_'):
            if r[pref+'eligible']!='1':
                assert not r.get(pref+'fixed_common')
                continue
            seen=tuple(map(int,r[pref+'seen'].split('/')));real=tuple(map(int,r[pref+'actual'].split('/')))
            for qname in ('fixed','mirror'):
                q=int(r[pref+qname+'_q'])
                assert label(best(*real,q))==r[pref+qname+'_actual']
                assert (r[pref+qname+'_common']=='none')==(seen[0]+seen[1]<=q<=seen[0]+h)
            if k%2==0:
                assert (r[pref+'fixed_common']=='none')==(h>=seen[1]+abs(seen[0]-seen[2]))
    reps=checks=0
    with gzip.open(data/'representatives.jsonl.gz','rt',encoding='utf8') as f:
        for line in f:
            rep=json.loads(line)
            checks+=audit_frame(rep,index[str(rep['seed']),str(rep['flow']),rep['id']]);reps+=1
    print(len(case_rows),'tapes,',len(observations),'unique first sightings;',comparable,'middle-lane single-transition cases; graph audit',
          reps,'physical frames;',checks,'transport completions from retained frames')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('data',nargs='?',type=Path,default=HERE/'data')
    audit(p.parse_args().data)
