"""Seed-level outcomes, same-input paired changes, and burdens of individual cars."""
import argparse
from collections import Counter,defaultdict
from itertools import groupby
import json
from math import ceil
from pathlib import Path
import shutil
from statistics import mean,median
from zipfile import ZipFile,ZIP_DEFLATED
from long_runs import HERE,FLOWS,MODES,SEEDS,short
from aggregate import read
from evaluate import write


def flag(row,key):
    return row.get(key)=='1'


def nz(rows,key):
    return sum(int(r[key]) for r in rows if r.get(key) not in ('',None))


def ratio(a,b):
    return None if not b else a/b


def percentile(values,pct):
    return sorted(values)[ceil(len(values)*pct)-1] if values else None


def summarize(directory):
    status=json.loads((directory/'case.json').read_bytes())
    tags={k:status[k] for k in ('seed','flow','mode')}
    cohorts=read(directory/'cohorts.csv.gz')
    cars=read(directory/'vehicles.csv.gz')
    natural_good=read(directory/'natural_good.csv.gz')
    metrics={k:v for k,v in status.items() if not isinstance(v,(dict,list))}
    stagecost=[];dist=[]
    for kind,prefix in [('request','req'),('natural_upstream','nat')]:
        labels=[r for r in cohorts if r['kind']==kind]
        up=[r for r in labels if flag(r,'up_stable')]
        mid=[r for r in up if flag(r,'neck_stable')]
        both=[r for r in mid if flag(r,'out_stable')]
        out=[r for r in up if flag(r,'out_stable')]
        quantities=dict(total=len(labels),formed=len(up),up_observable=nz(labels,'up_full_window'),
                        neck=len(mid),neck_obs=nz(up,'neck_full_window'),out=len(out),out_obs=nz(up,'out_full_window'),
                        both=len(both),out_obs_after_neck=nz(mid,'out_full_window'),regained=len(out)-len(both),
                        both_ratio=ratio(len(both),len(up)),coverage=ratio(len(up),len(labels)),
                        formed_unique_cars=len({k for r in up for k in r['ids'].split()}))
        if kind=='natural_upstream':
            # This denominator includes all valid upper-section anchor windows.
            quantities['coverage']=ratio(len(up),status['up_eligible_windows'])
        metrics.update({prefix+'_'+k:v for k,v in quantities.items()})
        for stage,window in [('neck',up),('out',mid)]:
            comparable=[r for r in window if r.get(stage+'_actual') not in ('',None)]
            met=[r for r in comparable if flag(r,stage+'_target_met')]
            stagecost.append(dict(**tags,kind=kind,stage=stage,prior_originals=len(window),observable_endpoints=len(comparable),
                     actual_all_comparable=nz(comparable,stage+'_actual'),target_count_correct=len(met),
                     stable=nz(window,stage+'_stable'),actual_when_count_correct=nz(met,stage+'_actual'),
                     minimum_when_count_correct=nz(met,stage+'_conditional_min'),
                     at_minimum=sum(int(r[stage+'_actual'])==int(r[stage+'_conditional_min']) for r in met)))
    entered=[r for r in cars if r['entered_s']!='']
    assert len(entered)==status['entered'] and len(cars)==status['requested']
    for stage in ('up','neck','out'):
        good=[r for r in natural_good if r['section']==stage]
        assert len(good)==status[stage+'_good_windows']
        assert len({k for r in good for k in r['ids'].split()})==status[stage+'_covered_vehicles']
        metrics[stage+'_window_fraction']=ratio(len(good),status[stage+'_eligible_windows'])
        metrics[stage+'_covered_fraction']=ratio(status[stage+'_covered_vehicles'],status[stage+'_passed'])
    for stage in ('neck','out'):
        values=[int(r[stage+'_crossings']) for r in entered]
        rev=[int(r[stage+'_opposites']) for r in entered]
        freq=Counter(values)
        for n,count in sorted(freq.items()):
            dist.append(dict(**tags,stage=stage,individual_crossings=n,vehicles=count))
        metrics.update({stage+'_'+k:v for k,v in dict(cross=sum(values),mean=mean(values) if values else None,
            indiv_max=max(values,default=0),q50=percentile(values,.5),q95=percentile(values,.95),q99=percentile(values,.99),
            ever_changed=sum(x>0 for x in values),repeat_vehicles=sum(x>=2 for x in values),
            reversal_vehicles=sum(x>0 for x in rev),reversal_events=sum(rev)).items()})
    assert sum(nz(cars,s+'_crossings') for s in ('up','neck','out','after'))==status['all_crossings']
    return metrics,cohorts,cars,stagecost,dist


PAIR_FIELDS=('req_formed','req_both','req_both_ratio','nat_formed','nat_neck','nat_out','nat_both','nat_both_ratio',
    'up_good_windows','neck_good_windows','out_good_windows','up_covered_vehicles','neck_covered_vehicles','out_covered_vehicles',
    'up_window_fraction','neck_window_fraction','out_window_fraction','all_crossings','neck_cross','out_cross',
    'neck_reversal_vehicles','out_reversal_vehicles','neck_reversal_events','out_reversal_events',
    'neck_repeat_vehicles','out_repeat_vehicles','neck_mean','out_mean','neck_q95','out_q95','neck_q99','out_q99',
    'neck_indiv_max','out_indiv_max')


def pairs(base,other):
    a,ca,va,*_=base
    b,cb,vb,*_=other
    assert a['hash']==b['hash'] and a['requested']==b['requested']
    tags={k:b[k] for k in ('seed','flow','mode')}
    contrasts=[]
    for metric in PAIR_FIELDS:
        av,bv=a[metric],b[metric]
        scale=100. if metric.endswith(('_ratio','_fraction')) else 1.
        contrasts.append(dict(**tags,metric=metric,unit='percentage_points' if scale==100 else 'native',
                baseline=None if av is None else av*scale,candidate=None if bv is None else bv*scale,
                difference=None if av is None or bv is None else (bv-av)*scale,
                baseline_upstream_n=a['nat_formed'] if metric.startswith('nat_') else a['req_formed'] if metric.startswith('req_') else None,
                candidate_upstream_n=b['nat_formed'] if metric.startswith('nat_') else b['req_formed'] if metric.startswith('req_') else None))
    matches=[]
    for kind in ('request','natural_upstream'):
        def selected(rows):
            return {frozenset(r['ids'].split()):flag(r,'neck_stable') and flag(r,'out_stable')
                    for r in rows if r['kind']==kind and flag(r,'up_stable')}
        x,y=selected(ca),selected(cb)
        common=x.keys()&y.keys()
        matches.append(dict(**tags,kind=kind,base_formed=len(x),candidate_formed=len(y),same_six_formed_both=len(common),
            retained_by_both=sum(x[k] and y[k] for k in common),retained_only_base=sum(x[k] and not y[k] for k in common),
            retained_only_candidate=sum(y[k] and not x[k] for k in common),retained_by_neither=sum(not x[k] and not y[k] for k in common)))
    lhs={r['id']:r for r in va};rhs={r['id']:r for r in vb}
    assert lhs.keys()==rhs.keys()
    ids=[k for k in lhs if lhs[k]['entered_s'] and rhs[k]['entered_s']]
    def df(k,field):
        return float(rhs[k][field])-float(lhs[k][field])
    received=dict(**tags,requested=len(lhs),both_entered=len(ids),
                  only_base_entered=sum(bool(lhs[k]['entered_s']) and not bool(rhs[k]['entered_s']) for k in lhs),
                  only_candidate_entered=sum(bool(rhs[k]['entered_s']) and not bool(lhs[k]['entered_s']) for k in lhs),
                  time_diff=sum(abs(df(k,'entered_s'))>1e-6 for k in ids),max_abs_dt=max((abs(df(k,'entered_s')) for k in ids),default=0.),
                  x_diff=sum(abs(df(k,'actual_x'))>1e-6 for k in ids),lane_diff=sum(df(k,'actual_lane')!=0 for k in ids),
                  speed_diff=sum(abs(df(k,'actual_speed'))>1e-6 for k in ids))
    burdens=[]
    for stage in ('neck','out'):
        dx=[df(k,stage+'_crossings') for k in ids];dr=[df(k,stage+'_opposites') for k in ids]
        burdens.append(dict(**tags,stage=stage,same_cars=len(ids),fewer_cross=sum(x<0 for x in dx),
                    equal_cross=sum(x==0 for x in dx),more_cross=sum(x>0 for x in dx),
                    fewer_reversals=sum(x<0 for x in dr),equal_reversals=sum(x==0 for x in dr),more_reversals=sum(x>0 for x in dr)))
    return contrasts,matches,received,burdens


def aggregate(root,out,package=False):
    progress=json.loads((root/'progress.json').read_bytes())
    complete=[(j['seed'],j['flow']) for j in progress['completed']]
    if not complete:
        return
    out.mkdir(parents=True,exist_ok=True)
    cases=[];comparison=[];identity=[];burden=[];entries=[];stagecost=[];dist=[]
    for seed,flow in complete:
        family={m:summarize(root/'cases'/short.name(flow,seed,m)) for m in MODES}
        for m,(metrics,cohorts,cars,stage,freq) in family.items():
            cases.append(metrics);stagecost.extend(stage);dist.extend(freq)
            if m!=MODES[0]:
                paired,shared,ent,moves=pairs(family[MODES[0]],family[m])
                comparison.extend(paired);identity.extend(shared);entries.append(ent);burden.extend(moves)
    aggregation=[]
    key=lambda r:(r['flow'],r['mode'],r['metric'])
    for (flow,mode,metric),block in groupby(sorted(comparison,key=key),key=key):
        all_rows=list(block)
        rows=[r for r in all_rows if r['difference'] is not None]
        ds=[r['difference'] for r in rows]
        aggregation.append(dict(flow=flow,mode=mode,metric=metric,total_paired_tapes=len(all_rows),
             rate_comparable=len(rows),baseline_mean=mean(r['baseline'] for r in rows) if rows else None,
             candidate_mean=mean(r['candidate'] for r in rows) if rows else None,mean_difference=mean(ds) if ds else None,
             median_difference=median(ds) if ds else None,min_difference=min(ds,default=None),max_difference=max(ds,default=None),
             positive=sum(d>1e-9 for d in ds),tie=sum(abs(d)<=1e-9 for d in ds),negative=sum(d< -1e-9 for d in ds)))
    for f,rows in [('cases.csv',cases),('paired.csv.gz',comparison),('paired_flow.csv',aggregation),
                   ('shared_originals.csv',identity),('paired_cars.csv',burden),('entry_pairs.csv',entries),
                   ('conditional_cost.csv',stagecost),('burden_distribution.csv',dist)]:
        write(out/f,rows)
    if package:
        shutil.copy2(root/'frozen.json',out/'frozen.json')
        shutil.copy2(root/'progress.json',out/'completion.json')
        with ZipFile(out/'evidence.zip','x',compression=ZIP_DEFLATED) as z:
            for seed,flow in complete:
                for mode in MODES:
                    case=root/'cases'/short.name(flow,seed,mode)
                    for f in sorted(case.iterdir()):
                        z.write(f,case.name+'/'+f.name)
    print('complete groups',len(complete),'runs',len(cases),'paired policy contrasts',len(entries))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--package',action='store_true')
    args=p.parse_args()
    aggregate(args.root,args.out,args.package)
