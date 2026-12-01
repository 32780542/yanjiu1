"""Exact forks, entrant motion and rear headway on common observable times."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import analyze as parent

PROTOCOL=json.loads((HERE/'protocol.json').read_bytes())
WINDOWS=PROTOCOL['tapes']['windows_s']


def admissible(event):
    assert event['qualifies'] and event['lowers_first_command']
    assert 0 < event['initial_dx'] < 8 and abs(event['initial_e_offset']) <= .05 and abs(event['initial_e_vy']) < .05
    assert event['first_cap']+1e-9 < min(event['prior_speed'],event['safety_speed'])


def rear_pair(d,a,b,field):
    fixed=field=='b_signed_gap'
    prefix='fixed_rear' if fixed else 'dynamic_rear'
    def valid(r):
        return r['r_occupies']=='True' and r[field]!='' and (not fixed or r['b_occupies']=='True')
    times=sorted((t for t in a.keys() & b.keys() if valid(a[t]) and valid(b[t])),key=float)
    d[prefix+'_common_ticks']=len(times)
    if not times:
        d[prefix+'_change']='unavailable'
        return
    driver='b' if fixed else 'dynamic_id'
    for arm,rows in [('treated',a),('cancel',b)]:
        at=min(times,key=lambda t:float(rows[t][field]))
        d[prefix+'_'+arm+'_min']=float(rows[at][field])
        d[prefix+'_'+arm+'_min_t']=float(at)
        d[prefix+'_'+arm+'_min_id']=rows[at][driver]
        if fixed:
            d['b_ahead_'+arm]=any(float(rows[t][field])<0 for t in times)
    delta=d[prefix+'_treated_min']-d[prefix+'_cancel_min']
    d[prefix+'_delta_m']=delta
    d[prefix+'_change']='tighter' if delta<-.01 else 'wider' if delta>.01 else 'same_within_1cm'


def pair(result,root,flow,seed,lo,hi):
    parent.compare(result,root,flow,seed,lo,hi)
    d=result[-1]
    case=root/'cases'/f'f{flow}_s{seed}'
    ref=case/'treatment'
    if not (ref/'evidence.json').exists():
        return
    a=json.loads((ref/'evidence.json').read_bytes())
    ledger=a['screened'].get(str(lo),{})
    for metric in ('examined','still','narrow_and_still','eligible'):
        d['screen_'+metric]=ledger.get(metric,0)
    events=[e for e in a['events'] if e['window']==lo]
    assert len(events)==d['screen_eligible'] and len(events)<=1
    if not events:
        return
    x,=events
    admissible(x)
    d.update(initial_b=x['b'],initial_b_visible=x['b_visible'],initial_b_gap=x['initial_rear_gap'],
             initial_e_offset=x['initial_e_offset'],initial_e_vy=x['initial_e_vy'])
    if not d.get('verified'):
        return
    cancel=case/f'cancel_{lo}'
    b=json.loads((cancel/'evidence.json').read_bytes())
    y,=b['events']
    admissible(y)
    assert x['b']==y['b'] and x['initial_rear_gap']==y['initial_rear_gap'] and x['b_visible']==y['b_visible']
    assert x['initial_e_offset']==y['initial_e_offset'] and x['initial_e_vy']==y['initial_e_vy']
    for record,arm in [(a,'treated'),(b,'cancel')]:
        for metric in ('collisions','teleports'):
            d[arm+'_'+metric+'_in_6s']=sum(x['t']<=event[0]<=x['t']+6.+1e-8 for event in record[metric])
    for e,arm in [(x,'treated'),(y,'cancel')]:
        d[arm+'_motion_s']=None if e['motion'] is None else e['motion']-e['t']
        d[arm+'_center_s']=None if e['center'] is None else e['center']-e['t']
        d[arm+'_actual_motion_min_gap_m']=e['min_rear']
    if x['center'] is not None and y['center'] is not None:
        d['center_delta_s']=x['center']-y['center']
    if x['min_rear'] is not None and y['min_rear'] is not None:
        d['actual_motion_min_gap_delta_m']=x['min_rear']-y['min_rear']
    ta,tb=[{r['t']:r for r in parent.table(folder/f'trace_{lo}.csv.gz')} for folder in (ref,cancel)]
    for trace,event in [(ta,x),(tb,y)]:
        initial=trace[min(trace,key=float)]
        assert float(initial['t'])==event['t']
        assert abs(float(initial['e_x'])-float(initial['r_x'])-event['initial_dx'])<1.1e-6
        assert abs(float(initial['e_y'])-(event['source']+.5)*3.3-event['initial_e_offset'])<1e-6
        assert abs(float(initial['e_vy'])-event['initial_e_vy'])<1e-6
    times=ta.keys()&tb.keys()
    times=[t for t in times if all(g[t][k] for g in (ta,tb) for k in ('r_x','e_x'))]
    d['pair_whole_window_common_ticks']=len(times)
    for rows,arm in [(ta,'treated'),(tb,'cancel')]:
        d[arm+'_whole_window_min_er_gap_m']=min((float(rows[t]['e_x'])-float(rows[t]['r_x']) for t in times),default=None)
    if times:
        d['whole_window_min_er_gap_delta_m']=d['treated_whole_window_min_er_gap_m']-d['cancel_whole_window_min_er_gap_m']
    ra,rb=[{r['t']:r for r in parent.table(folder/f'rear_{lo}.csv.gz')} for folder in (ref,cancel)]
    if x['b']:
        for trace in (ra,rb):
            initial=trace[min(trace,key=float)]
            assert initial['b_observed']=='True' and initial['b']==x['b']
            assert abs(float(initial['b_signed_gap'])-x['initial_rear_gap'])<1.1e-6
    for kind in ('b_signed_gap','dynamic_gap'):
        rear_pair(d,ra,rb,kind)


def analyze(root,out,final=False):
    out.mkdir(exist_ok=True,parents=True)
    rows=[]
    for seed in PROTOCOL['tapes']['seeds']:
        for flow in PROTOCOL['tapes']['flows']:
            for lo,hi in WINDOWS:
                pair(rows,root,flow,seed,lo,hi)
    if final:
        progress=json.loads((root/'progress.json').read_bytes())
        assert progress['status'] in ('complete','deadline') and not any((root/'work').glob('*'))
        if progress['status']=='complete':
            assert not any(r['category'].endswith('_pending') for r in rows)
        sources=json.loads((root/'frozen.json').read_bytes())['sources']
        workspace=HERE.parents[5]
        assert all(hashlib.sha256((workspace/filename).read_bytes()).hexdigest()==expected for filename,expected in sources.items())
    parent.write(out/'pairs.csv',rows)
    summary=[]
    for flow in [*PROTOCOL['tapes']['flows'],'all']:
        subset=[r for r in rows if flow=='all' or r['flow']==flow]
        counts=Counter(r['category'] for r in subset)
        matched=[r for r in subset if r.get('verified')]
        result=dict(flow=flow,windows=len(subset),reference_windows=sum('screen_examined' in r for r in subset),
                    examined=sum(r.get('screen_examined',0) for r in subset),
                    still=sum(r.get('screen_still',0) for r in subset),narrow_and_still=sum(r.get('screen_narrow_and_still',0) for r in subset),
                    selected=sum(r.get('screen_eligible',0) for r in subset),verified=len(matched))
        for k in ('no_event','window_censored','reference_pending','cancel_pending','unknown_unmatched','unknown_physical',
                  'both_strict','treated_only','cancel_only','neither_strict'):
            result[k]=counts[k]
        for k in ('fixed_rear','dynamic_rear'):
            for cat in ('tighter','same_within_1cm','wider','unavailable'):
                result[k+'_'+cat]=sum(r[k+'_change']==cat for r in matched)
        for k in ('treated_collisions_in_6s','cancel_collisions_in_6s','treated_teleports_in_6s','cancel_teleports_in_6s'):
            result[k+'_windows']=sum(r[k]>0 for r in matched)
        summary.append(result)
    parent.write(out/'summary.csv',summary)
    rear=[]
    for category in ('both_strict','treated_only','cancel_only','neither_strict','unknown_physical'):
        members=[r for r in rows if r.get('verified') and r['category']==category]
        entry=dict(category=category,pairs=len(members))
        for prefix in ('dynamic_rear','fixed_rear'):
            for sign in ('tighter','same_within_1cm','wider','unavailable'):
                entry[prefix+'_'+sign]=sum(r[prefix+'_change']==sign for r in members)
        rear.append(entry)
    parent.write(out/'rear_by_outcome.csv',rear)
    print(summary[-1])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path);parser.add_argument('out',type=Path);parser.add_argument('--final',action='store_true')
    args=parser.parse_args();analyze(args.root,args.out,args.final)
