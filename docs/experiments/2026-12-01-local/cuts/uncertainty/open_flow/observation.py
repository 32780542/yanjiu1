"""Read-only reconstruction of each driver's first contraction observation."""
from collections import Counter, defaultdict, namedtuple
import csv
import gzip
from io import StringIO
from itertools import groupby
import json
from pathlib import Path
import sys
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from middle_lane import common,possible

Car=namedtuple('Car','id edge x y lane physical')
ROAD_STAGES=('all_up','across_drop','opening_visible','across_open')
ELIGIBLE=ROAD_STAGES[:2]


def actions(s):
    return {(0,):'stay',(-1,):'to_zero',(-1,0):'both',():'none'}[tuple(sorted(s))]


def link(rows,key):
    i=next(i for i,c in enumerate(rows) if c.id==key)
    left=right=i
    while left and rows[left].x-rows[left-1].x<=50:
        left-=1
    while right+1<len(rows) and rows[right+1].x-rows[right].x<=50:
        right+=1
    return rows[left:right+1]


def distribution(cars,reading='lane'):
    return tuple(sum(getattr(c,reading)==j for c in cars) for j in range(3))


def fmt(counts):
    return '/'.join(map(str,counts))


def measure(cars,ego,sight,flow,seed,t):
    visible=[c for c in cars if ego.x-100<=c.x<=ego.x+200]
    local=link(visible,ego.id); full=link(cars,ego.id)
    seen,actual=distribution(local),distribution(full)
    assert list(distribution(visible))==sight['visible_counts']
    assert sight['lane']==ego.lane and abs(sight['x']-ego.x)<1e-6 and round(sight['t']*10)==t
    rear=local[0].x-(ego.x-100)
    front=ego.x+200-local[-1].x
    certified=min(rear,front)>=50
    equal=local==full
    assert not certified or equal
    stage=('across_open' if any(c.edge=='out' for c in full) else
           'opening_visible' if any(c.edge=='neck' and c.x>=2050 for c in full) else
           'across_drop' if any(c.edge=='neck' for c in full) else 'all_up')
    k=len(full);h=k-len(local)
    before=sum(c.x<ego.x-100 for c in full);after=sum(c.x>ego.x+200 for c in full)
    assert h==before+after
    row=dict(flow=flow,seed=seed,id=ego.id,t_s=t/10,ego_x=ego.x,ego_lane=ego.lane,
             ego_physical_lane=ego.physical,road_stage=stage,n_visible=len(visible),visible_counts=fmt(distribution(visible)),
             n_local=len(local),seen=fmt(seen),k=k,actual=fmt(actual),hidden=h,hidden_behind=before,hidden_ahead=after,
             rear_blank_m=round(rear,6),front_blank_m=round(front,6),full_rear_x=full[0].x,full_front_x=full[-1].x,
             coverage='certified' if certified else 'whole_uncertified' if equal else 'omitted',
             in_full_lane_index_vs_world=sum(c.lane!=c.physical for c in full),
             eligible=int(ego.lane==1 and stage in ELIGIBLE))
    world_seen,world_full=distribution(local,'physical'),distribution(full,'physical')
    row.update(world_seen=fmt(world_seen),world_actual=fmt(world_full),
               world_eligible=int(ego.physical==1 and stage in ELIGIBLE))
    for prefix,allowed,counts,whole in [('',row['eligible'],seen,actual),
                                         ('world_',row['world_eligible'],world_seen,world_full)]:
        if not allowed:
            continue
        for variant,q in [('fixed',(k+1)//2),('mirror',k//2)]:
            shared,real=common(counts,h,q),possible(whole,q)
            assert real and shared<=real and ((not shared)==(counts[0]+counts[1]<=q<=counts[0]+h))
            if k%2==0:
                assert (not shared)==(h>=counts[1]+abs(counts[0]-counts[2]))
            row[prefix+variant+'_q']=q
            row[prefix+variant+'_common']=actions(shared)
            row[prefix+variant+'_actual']=actions(real)
    return row


def reasons(row,seed,centre):
    labels=[]
    if row['id']==centre:
        labels.append('middle_request')
    if seed==120201:
        labels.append(row['coverage'])
        if row['eligible']:
            labels.append('common_'+str({'both':2,'none':0,'to_zero':1,'stay':1}[row['fixed_common']]))
        if row['road_stage'] in ROAD_STAGES[2:]:
            labels.append(row['road_stage'])
    return labels


def read_archived(archive,case_name):
    with ZipFile(archive) as z:
        base=case_name+'/'
        old=json.loads(z.read(base+'case.json'))
        veh=list(csv.DictReader(StringIO(gzip.decompress(z.read(base+'vehicles.csv.gz')).decode())))
    return old,veh


def process(folder,flow,seed,archive,case_name):
    reference,vehicles=read_archived(archive,case_name)
    centre=vehicles[len(vehicles)//2]['id']
    result=json.loads((folder/'result.json').read_bytes())
    assert reference['hash']==result['input_sha256'] and reference['stop_s']==result['stop_s']
    assert reference['collision']==len(result['collisions']) and reference['teleports']==len(result['teleports'])
    first=result['first_closure']
    previous={}; records=[]; got=set(); already_kept=set(); reps=[]
    moves=defaultdict(list);frames_n=0
    with gzip.open(folder/'samples.csv.gz','rt',newline='') as f:
        reader=csv.reader(f); assert next(reader)==['t','id','edge','x','y','lane','speed','vy']
        for now,block in groupby(reader,key=lambda r:r[0]):
            step=round(float(now)*10); cars=[]; newly=[]
            for _,vid,edge,sx,sy,slane,_,_ in block:
                x,y,lane=float(sx),float(sy),int(slane)
                prev=previous.get(vid,lane)
                z=y/3.3
                phys=prev if abs(z-round(z))<=1e-6 else int(z//1)
                if phys!=prev:
                    stage='up' if x<1250 else 'neck' if x<2050 else 'out' if x<3120 else 'after'
                    moves[vid].append((step,stage,prev,phys))
                previous[vid]=phys
                car=Car(vid,edge,x,y,lane,phys)
                cars.append(car)
                if vid not in got and edge=='up' and 1250<=x<=1450:
                    newly.append(car)
            frames_n+=len(cars)
            if not newly:
                continue
            cars.sort(key=lambda c:(c.x,c.y,c.lane))
            for ego in sorted(newly,key=lambda c:(c.x,c.y,c.lane,c.id)):
                got.add(ego.id)
                row=measure(cars,ego,first[ego.id],flow,seed,step)
                records.append(row)
                tags=set(reasons(row,seed,centre))-already_kept
                if tags:
                    already_kept.update(tags)
                    reps.append(dict(tags=sorted(tags),id=ego.id,t_s=step/10,flow=flow,seed=seed,
                                     logged=first[ego.id],cars=[list(c) for c in cars]))
    assert got==set(first) and frames_n==reference['frames']
    actual_events=sorted((t,vid,a,b) for vid,events in moves.items() for t,_,a,b in events)
    assert actual_events==sorted((round(e['t']*10),e['id'],e['old'],e['new']) for e in result['crossings'])
    assert len(actual_events)==reference['all_crossings']
    for v in vehicles:
        vid=v['id']
        assert (float(v['entered_s']) if v['entered_s'] else None)==result['entered'].get(vid)
        assert (float(v['arrived_s']) if v['arrived_s'] else None)==result['arrived'].get(vid)
        for s in ('up','neck','out','after'):
            pairs=[(a,b) for _,stage,a,b in moves[vid] if stage==s]
            assert sum(abs(a-b) for a,b in pairs)==int(v[s+'_crossings'])
            assert sum(a==d and b==c for (a,b),(c,d) in zip(pairs,pairs[1:]))==int(v[s+'_opposites'])
    assert len(result['entered'])==reference['entered'] and len(result['arrived'])==reference['arrived']
    matched=dict(flow=flow,seed=seed,requested=len(vehicles),entered=reference['entered'],arrived=reference['arrived'],
                 hash=reference['hash'],frames=frames_n,world_crossings=len(actual_events),first_closure=len(got),
                 no_closure=reference['entered']-len(got),reps=len(reps),stop_s=result['stop_s'])
    return records,reps,matched
