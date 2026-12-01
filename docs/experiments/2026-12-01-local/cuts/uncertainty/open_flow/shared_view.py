"""Simultaneous member visibility from archived component extents and road geometry."""
import argparse
from decimal import Decimal
import gzip
import json
from pathlib import Path
from audit import reachable
from study import FLOWS,HERE,long_runs,write
from tables import read,ROAD_STAGES


def flags(r):
    rear=Decimal(r['full_rear_x']);front=Decimal(r['full_front_x'])
    span=front-rear
    return span<=100,span<=50,r['road_stage']=='all_up' and rear>=1250


def summarize(rows):
    truth=[(*flags(r),int(r['k'])) for r in rows]
    return dict(observations=len(rows),span_le_50=sum(b for a,b,c,k in truth),
                span_50_to_100=sum(a and not b for a,b,c,k in truth),span_gt_100=sum(not a for a,b,c,k in truth),
                all_members_see_group=sum(a for a,b,c,k in truth),all_members_certify_group=sum(b for a,b,c,k in truth),
                all_members_see_drop=sum(c for a,b,c,k in truth),
                all_see_group_and_drop=sum(a and c for a,b,c,k in truth),
                all_certify_group_and_see_drop=sum(b and c for a,b,c,k in truth),
                all_see_group_and_drop_nonsingleton=sum(a and c and k>1 for a,b,c,k in truth),
                all_certify_and_see_drop_nonsingleton=sum(b and c and k>1 for a,b,c,k in truth))


def check_samples(data,rows):
    idx={(r['seed'],r['flow'],r['id']):r for r in rows}
    samples=members=0
    with gzip.open(data/'representatives.jsonl.gz','rt') as f:
        for line in f:
            v=json.loads(line)
            record=idx[str(v['seed']),str(v['flow']),v['id']]
            cars={c[0]:c for c in v['cars']}
            group=reachable(cars,v['id'])
            yes=all_cert=see_drop=True
            for k in group:
                x=cars[k][2]
                local={j:c for j,c in cars.items() if -100<=c[2]-x<=200}
                same=reachable(local,k)
                yes &= same==group
                all_cert &= min(cars[j][2] for j in same)>=x-50 and max(cars[j][2] for j in same)<=x+150
                see_drop &= long_runs.short.runtime.visible_road(cars[k][1],x).closure_x is not None
            assert (yes,all_cert,see_drop)==flags(record)
            samples+=1;members+=len(group)
    return samples,members


def analyze(data):
    rows=read(data/'observations.csv.gz')
    samples,members=check_samples(data,rows)
    strata=[]
    for f in ('all',*map(str,FLOWS)):
        sel=[r for r in rows if f=='all' or r['flow']==f]
        for stage in ('all',*ROAD_STAGES):
            strata.append(dict(flow=f,road_stage=stage,**summarize([r for r in sel if stage=='all' or r['road_stage']==stage])))
    write(data/'shared_view.csv',strata)
    cases=[]
    for seed,flow in sorted({(r['seed'],r['flow']) for r in rows}):
        cases.append(dict(seed=seed,flow=flow,**summarize([r for r in rows if r['seed']==seed and r['flow']==flow])))
    write(data/'shared_view_by_tape.csv',cases)
    print(len(rows),'observations;',samples,'archived frames,',members,'member-specific local graphs and road views checked')
    for s in strata:
        if s['road_stage']=='all': print(s)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('data',type=Path,nargs='?',default=HERE/'data')
    analyze(p.parse_args().data)
