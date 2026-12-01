"""Pair only exactly matched event histories and audit strict results on compact traces."""
import argparse
from collections import Counter
import csv
import gzip
import json
from pathlib import Path
from statistics import median

from suite import REGISTERED,WINDOWS,fingerprints


def table(path):
    with gzip.open(path,'rt',encoding='utf8') as f:
        return list(csv.DictReader(f))


def write(path,rows):
    with path.open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)


def unknown(name):
    return name.startswith('unknown') or name=='already_moving'


def audit_event(folder,e,raw,omitted):
    anchor=e['window']
    frames=table(folder/f'trace_{anchor}.csv.gz')
    acts=table(folder/f'cap_{anchor}.csv.gz')
    assert acts and acts[0]['reason']=='gap_start' and float(acts[0]['t'])==e['t']
    assert float(acts[0]['cap'])==e['first_cap'] and (acts[0]['binding']=='True')==e['lowers_first_command']
    for i,a in enumerate(acts):
        assert (a['omitted']=='True')==omitted and (i==0 or a['reason']=='gap_hold')
        assert (float(a['cap'])<float(a['other_speed'])-1e-9)==(a['binding']=='True')
        assert float(a['t'])<e['t']+4.+1e-6
        expected=float(a['other_speed']) if omitted else min(float(a['cap']),float(a['other_speed']))
        assert abs(float(a['applied_speed'])-expected)<1e-9
    assert e['equivalence']['issued']>=e['equivalence']['vehicle_frames']-e['equivalence']['vehicle_count']
    if e['center'] is not None:
        move=[r for r in frames if e['motion']<=float(r['t'])<=e['center']]
        assert move and all(r['e_x'] and r['r_x'] for r in move)
        gaps=[float(r['e_x'])-float(r['r_x']) for r in move]
        neighbors=[abs(float(r[k])) for r in move for k in ('other_behind_dx','other_ahead_dx') if r[k]]
        assert abs(min(gaps)-e['min_rear'])<1e-6 and (min(neighbors) if neighbors else None)==e['min_other']
        cy=(e['target']+.5)*3.3
        occupies=all(abs(float(r['r_y'])-cy)<2.55 for r in move)
        direct=all(g>0 and not any(-g-1e-6<=float(r[k])<=1e-6 for k in ('other_behind_dx','other_ahead_dx') if r[k])
                   for r,g in zip(move,gaps))
        end=move[-1]
        assert abs(float(end['e_y'])-cy)<.05 and abs(float(end['e_vy']))<.05
        assert occupies==e['r_occupies'] and direct==e['direct_throughout']
        safe=not any(e['t']<=event[0]<=e['center'] for event in raw['collisions']+raw['teleports'])
        assert bool(occupies and direct and min(gaps)>=8-1e-6 and all(g>=8-1e-6 for g in neighbors) and safe)==e['strict']
    return frames,acts


def compare(rows,root,flow,seed,lo,hi):
    case=root/'cases'/f'f{flow}_s{seed}'
    d=dict(seed=seed,flow=flow,window=lo,window_end=hi)
    rows.append(d)
    filename=case/'treatment/evidence.json'
    if not filename.exists():
        d['category']='reference_pending'
        return
    a=json.loads(filename.read_bytes())
    x=next((e for e in a['events'] if e['window']==lo),None)
    if x is None:
        d['category']='no_event' if a['stop_s']>=hi else 'window_censored'
        return
    d.update(t=x['t'],r=x['r'],e=x['e'],initial_dx=x['initial_dx'],first_binding=x['lowers_first_command'],
             treated_outcome=x['outcome'],treated_strict=x['strict'],treated_end=x['center'],treated_min_gap=x['min_rear'])
    tf,ta=audit_event(case/'treatment',x,a,False)
    d.update(treated_cap_calls=len(ta),treated_binding_calls=sum(r['binding']=='True' for r in ta))
    d['treated_first_binding_s']=next((round(float(r['t'])-x['t'],4) for r in ta if r['binding']=='True'),None)
    directory=case/f'cancel_{lo}'
    filename=directory/'evidence.json'
    if not filename.exists():
        d['category']='cancel_pending'
        return
    b=json.loads(filename.read_bytes())
    y=next((e for e in b['events'] if e['window']==lo),None)
    d['same_demand_network_routes']=a['tape']==b['tape']
    diff=[]
    if not d['same_demand_network_routes']:
        diff.append('tape')
    if y is None:
        diff.append('lost_onset')
    else:
        diff.extend(k for k in ('window','t','r','e','source','target','initial_dx','brake','first_cap','prior_speed','safety_speed') if x[k]!=y[k])
        diff.extend(k for k in x['equivalence'] if x['equivalence'][k]!=y['equivalence'][k])
        if not x['r'] or not x['e']:
            diff.append('missing_identity')
    d.update(verified=not diff,mismatch=' '.join(diff))
    if diff:
        d['category']='unknown_unmatched'
        return
    cf,ca=audit_event(directory,y,b,True)
    d.update(cancel_outcome=y['outcome'],cancel_strict=y['strict'],cancel_end=y['center'],cancel_min_gap=y['min_rear'],
             cancel_cap_calls=len(ca),cancel_shadow_binding_calls=sum(r['binding']=='True' for r in ca),
             first_command_treated=float(ta[0]['applied_speed']),first_command_cancel=float(ca[0]['applied_speed']),
             vehicle_frames=x['equivalence']['vehicle_frames'],issued_commands=x['equivalence']['issued'],
             current_vehicle_count=x['equivalence']['vehicle_count'],demand_sha256=a['tape']['demand'],
             trigger_state_sha256=x['equivalence']['trigger_state_sha256'],world_prefix_sha256=x['equivalence']['world_prefix_sha256'],
             issued_prefix_sha256=x['equivalence']['issued_prefix_sha256'])
    assert d['first_binding']==(d['first_command_treated']<d['first_command_cancel']-1e-9)
    fa={r['t']:r for r in tf};fb={r['t']:r for r in cf}
    times=sorted(fa.keys()&fb.keys(),key=float)
    d['common_trace_ticks']=len(times)
    d['same_pair_state_at_trigger']=all(fa[times[0]][k]==fb[times[0]][k] for k in ('r_x','r_y','r_speed','r_vy','e_x','e_y','e_speed','e_vy'))
    assert d['same_pair_state_at_trigger']
    for part in ('r','e'):
        sx=part+'_x';sy=part+'_y';v=part+'_speed';vy=part+'_vy'
        observed=[t for t in times if fa[t][sx] and fb[t][sx]]
        different=[t for t in observed if any(abs(float(fa[t][k])-float(fb[t][k]))>1e-6 for k in (sx,sy,v,vy))]
        d[part+'_first_physical_difference_s']=round(float(different[0])-x['t'],5) if different else None
        d[part+'_max_abs_x_diff_m']=max((abs(float(fa[t][sx])-float(fb[t][sx])) for t in observed),default=None)
        practical=[t for t in observed if any(abs(float(fa[t][k])-float(fb[t][k]))>.01 for k in (sx,sy,v,vy))]
        d[part+'_first_over_centimetre_s']=round(float(practical[0])-x['t'],5) if practical else None
    d['category']='unknown_physical' if unknown(x['outcome']) or unknown(y['outcome']) else {
        (True,True):'both_strict',(True,False):'treated_only',(False,True):'cancel_only',(False,False):'neither_strict'
    }[x['strict'],y['strict']]


def analyze(root,out,final=False):
    out.mkdir(parents=True,exist_ok=True)
    rows=[]
    for seed in REGISTERED['tapes']['seeds']:
        for flow in REGISTERED['tapes']['flows']:
            for lo,hi in WINDOWS:
                compare(rows,root,flow,seed,lo,hi)
    if final:
        progress=json.loads((root/'progress.json').read_bytes())
        assert progress['status'] in ('complete','deadline') and not any((root/'work').iterdir())
        assert json.loads((root/'frozen.json').read_bytes())['sources']==fingerprints()
        if progress['status']=='complete':
            assert not any(r['category'].endswith('_pending') for r in rows)
    write(out/'pairs.csv',rows)
    counts=[]
    for flag in ('all','first_binding','first_redundant'):
        subset=rows if flag=='all' else [r for r in rows if 'first_binding' in r and r['first_binding']==(flag=='first_binding')]
        c=Counter(r['category'] for r in subset)
        matched=[r for r in subset if r.get('verified')]
        counts.append(dict(stratum=flag,registered_or_selected=len(subset),exact_pairs=len(matched),
                **{k:c[k] for k in ('no_event','window_censored','reference_pending','cancel_pending','unknown_unmatched',
                                  'both_strict','treated_only','cancel_only','neither_strict','unknown_physical')},
                measured_r_trajectory_changed=sum(r['r_first_physical_difference_s'] is not None for r in matched),
                measured_e_trajectory_changed=sum(r['e_first_physical_difference_s'] is not None for r in matched),
                r_difference_over_1cm_or_1cmps=sum(r['r_first_over_centimetre_s'] is not None for r in matched),
                e_difference_over_1cm_or_1cmps=sum(r['e_first_over_centimetre_s'] is not None for r in matched)))
    write(out/'counts.csv',counts)
    print(json.dumps(counts,ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path);parser.add_argument('out',type=Path);parser.add_argument('--final',action='store_true')
    a=parser.parse_args();analyze(a.root,a.out,a.final)
