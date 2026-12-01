"""Build denominator-explicit conditional transition and entry-pair summaries."""
import argparse
import csv
import gzip
from pathlib import Path
from evaluate import write


def read(path):
    op=gzip.open if path.suffix=='.gz' else open
    with op(path,'rt',encoding='utf8',newline='') as f:
        return list(csv.DictReader(f))


def true(row,key):
    return row.get(key)=='1'


def total(rows,key):
    return sum(int(r[key]) for r in rows if r.get(key) not in ('',None))


def aggregate(path):
    cases=read(path/'cases.csv')
    cohorts=read(path/'cohorts.csv.gz')
    cars=read(path/'vehicles.csv.gz')
    groups=[];natural=[];motion=[];pairs=[];conditional=[]
    for flow in sorted({r['flow'] for r in cases}):
        for mode in ('baseline','geometry','cropped','visible_slots'):
            group=[r for r in cohorts if (r['flow'],r['mode'])==(flow,mode)]
            runs=[r for r in cases if (r['flow'],r['mode'])==(flow,mode)]
            veh=[r for r in cars if (r['flow'],r['mode'])==(flow,mode)]
            for kind in ('request','natural_upstream'):
                observed=[r for r in group if r['kind']==kind]
                locked=[r for r in observed if true(r,'up_stable')]
                mid=[r for r in locked if true(r,'neck_stable')]
                held=[r for r in mid if true(r,'out_stable')]
                good_ids={(r['seed'],k) for r in locked for k in r['ids'].split()}
                groups.append(dict(flow=flow,mode=mode,kind=kind,groups=len(observed),
                    upstream_observable=total(observed,'up_full_window'),formed_upstream=len(locked),
                    distinct_vehicles_in_formed=len(good_ids),up_to_neck_observable=total(locked,'neck_full_window'),
                    stable_at_neck=len(mid),up_to_out_observable=total(locked,'out_full_window'),
                    stable_at_out=total(locked,'out_stable'),neck_to_out_observable=total(mid,'out_full_window'),
                    retained_both=len(held),neck_lost_then_out_regained=total(locked,'out_stable')-len(held)))
                for stage,population in [('neck',locked),('out',mid)]:
                    usable=[r for r in population if r.get(stage+'_actual') not in ('',None)]
                    met=[r for r in usable if true(r,stage+'_target_met')]
                    conditional.append(dict(flow=flow,mode=mode,kind=kind,stage=stage,
                        prior_stable_originals=len(population),full_endpoints=len(usable),
                        actual_for_all_usable=total(usable,stage+'_actual'),correct_end_counts=len(met),
                        actual_for_correct=total(met,stage+'_actual'),conditional_min_for_correct=total(met,stage+'_conditional_min'),
                        at_conditional_min=sum(int(r[stage+'_actual'])==int(r[stage+'_conditional_min']) for r in met)))
            for stage in ('up','neck','out'):
                natural.append(dict(flow=flow,mode=mode,section=stage,completed_runs=len(runs),
                    passed=total(runs,stage+'_passed'),eligible=total(runs,stage+'_eligible_windows'),
                    stable_windows=total(runs,stage+'_good_windows'),
                    distinct_vehicles_in_stable_windows=total(runs,stage+'_covered_vehicles')))
            for stage in ('neck','out'):
                eligible=[r for r in veh if r['entered_s']!='']
                motion.append(dict(flow=flow,mode=mode,stage=stage,entered=len(eligible),
                    passed_checkpoint=sum(r[stage+'_checkpoint_s']!='' for r in eligible),
                    actual_crossings=total(eligible,stage+'_crossings'),individual_max=max(
                        (int(r[stage+'_crossings']) for r in eligible),default=0),
                    repeated_vehicles=sum(int(r[stage+'_crossings'])>=2 for r in eligible),
                    reversal_vehicles=sum(int(r[stage+'_opposites'])>0 for r in eligible),
                    reversal_events=total(eligible,stage+'_opposites')))
            if mode=='baseline':
                continue
            base={(r['seed'],r['id']):r for r in cars if r['flow']==flow and r['mode']=='baseline'}
            comparable=[(r,base[r['seed'],r['id']]) for r in veh if r['entered_s'] and base[r['seed'],r['id']]['entered_s']]
            def diff(pair,field):
                a,b=pair
                return abs(float(a[field])-float(b[field]))
            pairs.append(dict(flow=flow,mode=mode,requested=len(veh),both_entered=len(comparable),
                entry_time_diff=sum(diff(p,'entered_s')>1e-6 for p in comparable),
                max_abs_dt_s=round(max((diff(p,'entered_s') for p in comparable),default=0.),4),
                different_x=sum(diff(p,'actual_x')>1e-6 for p in comparable),
                different_lane=sum(diff(p,'actual_lane')>0 for p in comparable),
                different_speed=sum(diff(p,'actual_speed')>1e-6 for p in comparable)))
    for f,rows in [('retention.csv',groups),('local_coverage.csv',natural),
                   ('lane_motion.csv',motion),('entry_pairs.csv',pairs),('cohort_travel.csv',conditional)]:
        write(path/f,rows)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('data',type=Path)
    aggregate(p.parse_args().data)
