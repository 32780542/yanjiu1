"""Offline locked-identity vs contemporaneous physical six-car windows."""
import argparse
from bisect import bisect_left,bisect_right
from collections import Counter,defaultdict,namedtuple
import csv
from functools import cached_property
import gzip
from itertools import groupby
import json
from math import floor
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED

from simulate import FLOWS,SEEDS,MODES,HERE,name
from lane_assignment import solve_lanes

SECTIONS=(('up',1245,'up',3),('neck',2045,'neck',2),('out',3120,'out',3))
Car=namedtuple('Car','x y v lane edge')


class Frame(dict):
    @cached_property
    def ordered(self):
        return sorted(self,key=lambda k:(-self[k].x,self[k].lane,self[k].y,self[k].v))

    @cached_property
    def xs(self):
        return [-self[k].x for k in self.ordered]


def read_case(path):
    frames={}
    first={}
    passages=[{} for _ in SECTIONS]
    prev={}
    crosses=defaultdict(list)
    samples=0
    with gzip.open(path/'samples.csv.gz','rt') as stream:
        for time,block in groupby(csv.DictReader(stream),key=lambda row:row['t']):
            i=round(float(time)*10)
            f=Frame()
            for row in block:
                samples+=1
                k=row['id']
                x,y=float(row['x']),float(row['y'])
                z=y/3.3
                lane=prev.get(k,int(row['lane'])) if abs(z-round(z))<=1e-6 else floor(z)
                f[k]=Car(x,y,float(row['speed']),lane,row['edge'])
                first.setdefault(k,(i,f[k]))
                if k in prev and prev[k]!=lane:
                    crosses[k].append((i,x,prev[k],lane))
                prev[k]=lane
                for s,(_,threshold,_,_) in enumerate(SECTIONS):
                    if x>=threshold:
                        passages[s].setdefault(k,i)
            frames[i]=f
    result=json.loads((path/'result.json').read_bytes())
    recorded=sorted((round(c['t']*10),c['id'],c['old'],c['new']) for c in result['crossings'])
    reconstructed=sorted((i,k,old,new) for k,motions in crosses.items() for i,_,old,new in motions)
    assert recorded==reconstructed
    return frames,first,passages,crosses,result,samples


def stage_fit(cars,lanes):
    n=len(cars)
    counts=tuple(sum(c.lane==j for c in cars) for j in range(3))
    quota=(2,2,2) if lanes==3 else (3,3,0)
    d=5.5+.85*sum(c.v for c in cars)/n
    cols=[sorted((c.x for c in cars if c.lane==j),reverse=True) for j in range(3)]
    residual=[]
    for mirror in range(2 if lanes==2 else 1):
        aligned=[x+d*(i+((j+mirror)%2)*.5) for j,col in enumerate(cols) for i,x in enumerate(col)]
        mean=sum(aligned)/len(aligned)
        residual.append(max(abs(x-mean) for x in aligned))
    fit=min(residual)
    good=counts==quota and fit<=2 and max(c.v for c in cars)-min(c.v for c in cars)<=1 and all(
        abs(c.y-(c.lane+.5)*3.3)<=.1 for c in cars)
    return counts,fit,good


def contiguous(frame,cars):
    lo,hi=min(c.x for c in cars)+1e-6,max(c.x for c in cars)-1e-6
    if hi<=lo:
        return True
    # Equal-x outer cars at the two ends are physically tied.
    interior=bisect_left(frame.xs,-lo)-bisect_right(frame.xs,-hi)
    return interior==sum(lo<c.x<hi for c in cars)


def snapshot(frames,ids,step,section):
    _,_,edge,lanes=SECTIONS[section]
    snap=dict(t_s=step/10 if step is not None else None,full_frame=0,full_window=0,
              target_met=0,shape_1s=0,intact_1s=0,contiguous_now=0,stable=0)
    if len(ids)!=6 or step is None:
        return snap
    stable=whole=available=True
    for i in range(step-10,step+1):
        frame=frames.get(i,{})
        if not all(k in frame and frame[k].edge==edge for k in ids):
            available=stable=whole=False
            continue
        cars=[frame[k] for k in ids]
        counts,error,good=stage_fit(cars,lanes)
        adjacent=contiguous(frame,cars)
        stable=stable and good
        whole=whole and adjacent
        if i==step:
            snap.update(full_frame=1,counts='/'.join(map(str,counts)),fit_m=round(error,4),
                        target_met=int(counts==((2,2,2) if lanes==3 else (3,3,0))),
                        contiguous_now=int(adjacent),current_lanes=tuple(c.lane for c in cars))
    snap.update(full_window=int(available),shape_1s=int(available and stable),
                intact_1s=int(available and whole),stable=int(available and stable and whole))
    return snap


def phase_bounds(ids,prior,current,events,lanes):
    if not prior.get('full_frame') or not current.get('full_frame'):
        return {}
    t0=round(prior['t_s']*10)
    t1=round(current['t_s']*10)
    actual=sum(abs(b-a) for k in ids for i,x,a,b in events[k] if t0<i<=t1)
    goal=(2,2,2) if lanes==3 else (3,3,0)
    plan=solve_lanes(prior['current_lanes'],goal)
    return dict(actual=actual,conditional_min=plan.total,
                excess_if_target_met=actual-plan.total if current['target_met'] else None)


def clean(snap):
    return {k:v for k,v in snap.items() if k!='current_lanes'}


def summarize_case(path,flow,seed,mode):
    tag=dict(flow=flow,seed=seed,mode=mode)
    frames,first,passages,events,res,frames_n=read_case(path)
    tape=json.loads((path/'input.json').read_bytes())
    all_ids=[row['vehicle_id'] for row in tape]
    windows,cohorts,cars=[],[],[]
    natural={}
    for s,sec in enumerate(SECTIONS):
        for anchor,step in passages[s].items():
            f=frames[step]
            order=f.ordered
            start=order.index(anchor)
            ids=tuple(order[start:start+6])
            snap=snapshot(frames,ids,step,s)
            windows.append(dict(**tag,section=sec[0],anchor=anchor,ids=' '.join(ids),**clean(snap)))
            if s==0 and snap.get('stable'):
                natural.setdefault(frozenset(ids),(ids,step))
    def locked(kind,number,ids,upstep=None):
        prior=None
        row=dict(**tag,kind=kind,number=number,ids=' '.join(ids))
        for s,(stage,_,_,lanes) in enumerate(SECTIONS):
            reached=[passages[s][k] for k in ids if k in passages[s]]
            step=upstep if s==0 and upstep is not None else min(reached,default=None)
            snap=snapshot(frames,ids,step,s)
            row.update({stage+'_'+k:v for k,v in clean(snap).items()})
            if prior:
                row.update({stage+'_'+k:v for k,v in phase_bounds(ids,prior,snap,events,lanes).items()})
            prior=snap
        cohorts.append(row)
    for j in range(len(all_ids)//6):
        locked('request',j,tuple(all_ids[6*j:6*j+6]))
    for j,(ids,step) in enumerate(natural.values()):
        locked('natural_upstream',j,ids,step)
    for index,row in enumerate(tape):
        k=row['vehicle_id']
        entry=first.get(k)
        rec=dict(**tag,id=k,request_index=index,scheduled_s=row['requested_s'],requested_lane=row['lane'],
            entered_s=entry[0]/10 if entry else None,actual_x=entry[1].x if entry else None,
            actual_lane=entry[1].lane if entry else None,actual_speed=entry[1].v if entry else None,
            arrived_s=res['arrived'].get(k))
        for idx,(stage,*_) in enumerate(SECTIONS):
            rec[stage+'_checkpoint_s']=passages[idx][k]/10 if k in passages[idx] else None
        for section,low,high in [('up',-1,1250),('neck',1250,2050),('out',2050,3120),('after',3120,float('inf'))]:
            acts=[(a,b) for i,x,a,b in events[k] if low<=x<high]
            rec[section+'_crossings']=sum(abs(a-b) for a,b in acts)
            rec[section+'_opposites']=sum(a==d and b==c for (a,b),(c,d) in zip(acts,acts[1:]))
        cars.append(rec)
    status=dict(**tag,requested=len(tape),entered=len(res['entered']),arrived=len(res['arrived']),
        left_in_road=len(res['entered'])-len(res['arrived']),not_entered=len(tape)-len(res['entered']),
        collision=len(res['collisions']),teleports=len(res['teleports']),stop_s=res['stop_s'],
        frames=frames_n,all_crossings=sum(len(v) for v in events.values()),request_tail=len(tape)%6,hash=res['input_sha256'])
    for section,(stage,*_) in enumerate(SECTIONS):
        local=[w for w in windows if w['section']==stage]
        good=[w for w in local if w['stable']]
        status.update({stage+'_passed':len(passages[section]),stage+'_eligible_windows':sum(w['full_window'] for w in local),
                       stage+'_good_windows':len(good),
                       stage+'_covered_vehicles':len({k for w in good for k in w['ids'].split()})})
    return status,cohorts,windows,cars


def write(path,rows):
    columns=dict.fromkeys(k for row in rows for k in row)
    opener=gzip.open if path.suffix=='.gz' else open
    with opener(path,'wt',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,columns)
        w.writeheader()
        w.writerows(rows)


def summarize(root,out):
    cases,cohorts,windows,cars=[],[],[],[]
    out.mkdir(parents=True,exist_ok=True)
    for flow in FLOWS:
        for seed in SEEDS:
            for mode in MODES:
                status,c,w,e=summarize_case(root/name(flow,seed,mode),flow,seed,mode)
                cases.append(status);cohorts.extend(c);windows.extend(w);cars.extend(e)
            assert len({r['hash'] for r in cases[-len(MODES):]})==1
    for f,rows in [('cases.csv',cases),('cohorts.csv.gz',cohorts),('windows.csv.gz',windows),('vehicles.csv.gz',cars)]:
        write(out/f,rows)
    with ZipFile(out/'representatives.zip','x',compression=ZIP_DEFLATED) as z:
        for mode in ('baseline','geometry'):
            folder=root/name(1750,120127,mode)
            for item in ('result.json','input.json','samples.csv.gz','sumo.log'):
                z.write(folder/item,folder.name+'/'+item)
    print(len(cases),'runs,',len(cohorts),'locked cohorts,',len(windows),'section anchors,',
          len(cars),'vehicle requests; total frames',sum(r['frames'] for r in cases))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path);p.add_argument('out',type=Path)
    args=p.parse_args()
    summarize(args.root,args.out)
