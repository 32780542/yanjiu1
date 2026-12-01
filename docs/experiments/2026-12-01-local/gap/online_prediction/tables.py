"""All first opportunities, with known and unknown outcome denominators."""
import argparse
from collections import Counter,defaultdict
import json
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED,ZipFile
from study import HERE,OLD,FLOWS,MOD,long,read,write

PRED=('active','coast','infeasible','not_applicable')


def counts(rows):
    c=Counter(r['outcome'] for r in rows)
    unknown=sum(n for k,n in c.items() if k.startswith('unknown') or k=='already_moving')
    known=len(rows)-unknown
    motions=sum(bool(r['motion']) for r in rows)
    return dict(pairs=len(rows),unknown=unknown,known=known,started=motions,
            centered=sum(bool(r['center']) for r in rows),ahead_at_center=sum(r['ahead_at_center']=='True' for r in rows),
            strict=c['strict'],centered_not_strict=c['centered_but_not_strict'],
            no_movement_by_6s=sum(r['outcome']=='no_completion_by_6s' and not r['motion'] for r in rows),
            moving_unfinished_at_6s=sum(r['outcome']=='no_completion_by_6s' and bool(r['motion']) for r in rows),
            aborted=c['aborted_to_source'],wrong_direction=c['wrong_direction'],already_moving=c['already_moving'],
            unknown_identity=c['unknown_identity_or_track'],unknown_end=c['unknown_early_stop'],
            strict_fraction_all=c['strict']/len(rows) if rows else None,strict_fraction_known=c['strict']/known if known else None)


def strata(rows,flow,seed):
    all_rows=[]
    for pop in ('first_call','first_eligible','eligible_on_first_call'):
        eligible=([r for r in rows if r['first_call']==r['first_eligible']=='1'] if pop=='eligible_on_first_call'
                  else [r for r in rows if r[pop]=='1'])
        for gap in ('all','lt8','ge8'):
            bins=[r for r in eligible if gap=='all' or (float(r['initial_dx'])<8)==(gap=='lt8')]
            for pred in ('all',*PRED):
                cell=[r for r in bins if pred=='all' or r['prediction']==pred]
                all_rows.append(dict(flow=flow,seed=seed,population=pop,initial_gap=gap,prediction=pred,**counts(cell)))
    return all_rows


def tables(root,out):
    progress=json.loads((root/'progress.json').read_bytes())
    rows=[];cases=[];each=[];reps=[];subsequent=[]
    out.mkdir(parents=True,exist_ok=True)
    for s in progress['complete']:
        path=root/'cases'/long.short.name(s['flow'],s['seed'],MOD)
        events=read(path/'events.csv.gz')
        rows.extend(events)
        calls=s['call_counts']
        cases.append({**{k:v for k,v in s.items() if k not in ('call_counts','safety_ticks')},
                      **{'solver_'+k:v for k,v in calls.items()},
                      'initially_inapplicable':sum(r['first_call']=='1' and bool(r['inapplicable']) for r in events),
                      'later_first_eligible':sum(r['first_call']=='0' and r['first_eligible']=='1' for r in events)})
        each+=strata(events,s['flow'],s['seed'])
        started=defaultdict(list)
        for act in read(OLD/'checkpoint/cases'/path.name/'receptions.csv.gz'):
            started[act['e'],act['r']].append(float(act['t']))
        for pred in PRED[:3]:
            strict=[r for r in events if r['first_eligible']=='1' and r['prediction']==pred and r['outcome']=='strict']
            later=sum(any(float(r['t'])<t<float(r['motion']) for t in started[r['e'],r['r']]) for r in strict)
            subsequent.append(dict(flow=s['flow'],seed=s['seed'],first_prediction=pred,strict=len(strict),
                                   same_pair_later_start_before_motion=later,no_such_later_start=len(strict)-later))
        if s['reps']:
            reps.append(path)
    write(out/'candidates.csv.gz',rows)
    write(out/'physical.csv',cases)
    write(out/'subsequent_starts.csv',subsequent)
    write(out/'by_tape.csv.gz',each)
    pooled=[]
    for flow in ('all',*map(str,FLOWS)):
        cells=[r for r in rows if flow=='all' or r['flow']==flow]
        pooled+=strata(cells,flow,'pooled')
    write(out/'summary.csv',pooled)
    reasons=[]
    for pop in ('first_call','first_eligible'):
        bins=defaultdict(list)
        for r in rows:
            if r[pop]=='1':
                bins[r['prediction'],r['reason'],r['inapplicable']].append(r)
        for (pred,reason,issue),group in sorted(bins.items()):
            reasons.append(dict(population=pop,prediction=pred,solver_reason=reason,initial_issue=issue,**counts(group)))
    write(out/'reasons.csv',reasons)
    with ZipFile(out/'representatives.zip','w',compression=ZIP_DEFLATED) as z:
        for folder in reps:
            z.write(folder/'selected.csv.gz',folder.name+'.csv.gz')
    for file in ('frozen','progress'): shutil.copy2(root/(file+'.json'),out/(file+'.json'))
    print(len(cases),'tapes;',len(rows),'scored windows;',sum(int(r['first_eligible']) for r in rows),
          'first eligible pairs;',sum(int(r['representative']) for r in rows),'preregistered clips')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args();tables(a.root,a.out)
