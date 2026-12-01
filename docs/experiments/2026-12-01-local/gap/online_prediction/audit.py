"""Recompute every saved solver return and independently score the selected raw clips."""
import argparse
from collections import Counter,defaultdict
import csv
import gzip
from io import StringIO
import json
from pathlib import Path
from zipfile import ZipFile
from study import HERE,OLD,MOD,local_gap,long,read,sources


def verify_plan(r):
    def body(dx,v):
        return local_gap.Body(float(r[dx]),float(r[v])) if r[dx]!='' else None
    p=local_gap.plan_gap(float(r['ego_v']),body('initial_dx','entrant_v'),body('leader_dx','leader_v'),
                         body('follower_dx','follower_v'))
    assert r['reason']==p.reason and bool(int(r['solver_feasible']))==p.feasible and abs(float(r['brake'])-p.brake)<1e-10
    category='active' if p.feasible and p.brake>=.01 else 'coast' if p.feasible else 'infeasible'
    assert category==r['solver_class']
    assert r['receiver_target']==r['entrant_target']==r['target'] and abs(int(r['source'])-int(r['target']))==1
    issue='already_moving' if abs(float(r['entrant_vy']))>=.05 or abs(float(r['entrant_y'])-(int(r['source'])+.5)*3.3)>.05 else 'not_ahead' if float(r['initial_dx'])<=0 else ''
    assert issue==r['inapplicable'] and r['prediction']==('not_applicable' if issue else category)


def frames(raw):
    worlds=defaultdict(dict)
    for r in csv.DictReader(StringIO(gzip.decompress(raw).decode())):
        worlds[round(10*float(r['t']))][r['id']]=(float(r['x']),float(r['y']),float(r['vy']),float(r['speed']),int(r['lane']))
    return worlds


def score(world,r,safety):
    start=round(10*float(r['t']))
    e,receiver=r['e'],r['r']
    old=(int(r['source'])+.5)*3.3;target=(int(r['target'])+.5)*3.3
    side=1 if target>old else -1
    onset=None;window=[]
    for t in range(start,start+61):
        if t not in world: return 'unknown_early_stop'
        state=world[t]
        if e not in state or receiver not in state: return 'unknown_identity_or_track'
        x,y,vy,_,_=state[e];rx,ry,_,_,_=state[receiver]
        if t==start:
            assert abs(x-rx-float(r['initial_dx']))<2e-6 and abs(rx-float(r['initial_x']))<1e-6
            assert abs(state[e][3]-float(r['entrant_v']))<1e-6 and abs(state[receiver][3]-float(r['ego_v']))<1e-6
            for idname,dx,speed in [('f','leader_dx','leader_v'),('b','follower_dx','follower_v')]:
                if r[idname]:
                    neighbor=state[r[idname]]
                    assert abs(neighbor[0]-rx-float(r[dx]))<2e-6 and abs(neighbor[3]-float(r[speed]))<1e-6
            if (abs(y-old)>.05 or abs(vy)>=.05): return 'already_moving'
        if onset is None:
            if (y-old)*side<-.05 or vy*side<-.05: return 'wrong_direction'
            if (y-old)*side>.05 or vy*side>=.05: onset=t
        if onset is not None:
            peers=[px for k,(px,py,_,_,_) in state.items() if k!=e and k!=receiver and abs(py-target)<2.55]
            window.append(abs(ry-target)<2.55 and x-rx>=8.-1e-6 and not any(rx-1e-6<=p<=x+1e-6 or abs(p-x)<8.-1e-6 for p in peers))
            if abs(y-target)<.05 and abs(vy)<.05:
                return 'strict' if all(window) and not any(start<=s<=t for s in safety) else 'centered_but_not_strict'
            if abs(y-old)<.05 and abs(vy)<.05: return 'aborted_to_source'
    return 'no_completion_by_6s'


def audit(data):
    rows=read(data/'candidates.csv.gz')
    manifest=json.loads((data/'frozen.json').read_bytes())
    assert sources()==manifest['sources']
    cases=json.loads((data/'progress.json').read_bytes())['complete']
    grouped=defaultdict(list)
    for r in rows:
        verify_plan(r)
        grouped[int(r['flow']),int(r['seed'])].append(r)
    replayed=0
    with ZipFile(data/'representatives.zip') as z:
        for c in cases:
            records=grouped[c['flow'],c['seed']]
            for kind in ('first_call','first_eligible'):
                selected=[r for r in records if r[kind]=='1']
                assert len(selected)==len({(r['e'],r['r']) for r in selected})==c['first_calls' if kind=='first_call' else 'first_eligible']
            assert all(r['first_call']=='1' or r['first_eligible']=='1' for r in records)
            pairs=defaultdict(list)
            for r in records:pairs[r['e'],r['r']].append(r)
            for seq in pairs.values():
                seq.sort(key=lambda r:float(r['t']))
                assert seq[0]['first_call']=='1' and (len(seq)==1 or (len(seq)==2 and seq[0]['inapplicable'] and float(seq[0]['t'])<float(seq[1]['t'])))
            ref=long.short.name(c['flow'],c['seed'],MOD)
            old=json.loads((OLD/'checkpoint/cases'/ref/'case.json').read_bytes())
            assert (old['hash'],old['frames'],old['all_crossings'],old['entered'],old['arrived'])==(c['hash'],c['frames'],c['crossings'],c['entered'],c['arrived'])
            logged=json.loads((OLD/'checkpoint/cases'/ref/'trigger_counts.json').read_bytes())['calls']
            solving={k:v for k,v in logged.items() if k.startswith('gap_') and k!='gap_hold'}
            all_calls=c['call_counts']
            assert sum(solving.values())==all_calls['calls']
            assert all_calls.get('active',0)==solving.get('gap_start',0)
            assert all_calls.get('coast',0)==solving.get('gap_coast',0)+solving.get('gap_yield',0)
            for reason,n in all_calls.items():
                if reason.startswith('reason_'):
                    key=reason.removeprefix('reason_')
                    assert n==solving.get('gap_'+key,0)+(solving.get('gap_start',0) if key=='yield' else 0)
            reps=[r for r in records if r['representative']=='1']
            if not reps: continue
            world=frames(z.read(ref+'.csv.gz'))
            for r in reps:
                actual=score(world,r,c['safety_ticks'])
                assert actual==r['outcome'],(ref,r['event'],r['outcome'],actual)
                replayed+=1
    print(len(cases),'tapes,',len(rows),'captured solver outputs matched,',replayed,'six-second windows independently checked')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('data',type=Path,nargs='?',default=HERE/'data')
    audit(p.parse_args().data)
