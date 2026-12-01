"""Select first currently hard event per window; retain exactly the frozen actuator fork."""
from collections import Counter,defaultdict
from contextlib import ExitStack
import csv
import gzip
from itertools import groupby
from pathlib import Path
import sys
from unittest.mock import patch
from xml.etree import ElementTree

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import physics as old

WINDOWS=((0,300),(300,600))


class EligibleEvents(dict):
    def __setitem__(self,window,event):
        if event['qualifies']:
            super().__setitem__(window,event)


class HardEvent(old.Experiment):
    def __init__(self,target):
        super().__init__(target)
        self.events=EligibleEvents()
        self.screened=defaultdict(Counter)

    def snapshot(self,ego,rows,group,target,prior,original_mem,frame,entrant,cap,safety,own):
        anchor=self.window(ego.time)
        source_center=(entrant.lane+.5)*3.3
        dx=entrant.x-ego.x
        still=abs(entrant.y-source_center)<=.05 and abs(entrant.vy)<.05
        narrow=0.<dx<8.
        binding=cap<min(prior,safety)-1e-9
        ledger=self.screened[anchor]
        ledger['examined']+=1
        ledger['still']+=int(still)
        ledger['narrow_and_still']+=int(narrow and still)
        if not (still and narrow and binding):
            return dict(qualifies=False)
        ledger['eligible']+=1
        event=super().snapshot(ego,rows,group,target,prior,original_mem,frame,entrant,cap,safety,own)
        rear=max((c for c in rows if c.x<ego.x and old.policy.r._occupies(c,ego.lane,0.)),key=lambda c:c.x,default=None)
        tracks=frame.f_back.f_locals['track'].tracks[self.receiver]
        by_local={i:k for k,i in tracks.items()}
        event.update(qualifies=True,initial_e_offset=entrant.y-source_center,initial_e_vy=entrant.vy,
                     b=by_local.get(rear.track) if rear is not None else None,
                     b_visible=rear is not None,initial_rear_gap=ego.x-rear.x if rear is not None else None)
        return event


def rear_trace(path,events):
    result={e['window']:[] for e in events}
    with gzip.open(path,'rt',encoding='utf8') as f:
        for tick,block in groupby(csv.DictReader(f),lambda r:round(float(r['t'])*10)):
            active=[e for e in events if round(10*e['t'])<=tick<=round(10*e['t'])+60]
            if not active:
                continue
            states={r['id']:(float(r['x']),float(r['y'])) for r in block}
            for e in active:
                cy=(e['target']+.5)*3.3
                rr=states.get(e['r'])
                bb=states.get(e['b'])
                row=dict(t=tick/10,r_observed=rr is not None,r_occupies=False,b=e['b'],b_observed=bb is not None,b_occupies=False,
                         b_signed_gap=None,dynamic_id=None,dynamic_gap=None)
                if rr:
                    rx,ry=rr
                    row['r_occupies']=abs(ry-cy)<2.55
                    if bb:
                        row['b_occupies']=abs(bb[1]-cy)<2.55
                        row['b_signed_gap']=rx-bb[0]
                    if row['r_occupies']:
                        behind=min(((rx-x,k) for k,(x,y) in states.items() if k!=e['r'] and x<=rx and abs(y-cy)<2.55),default=None)
                        if behind:
                            row['dynamic_gap'],row['dynamic_id']=behind
                result[e['window']].append(row)
    return result


def run(flow,seed,out,native,target=None):
    exp=HardEvent(target)
    tape=old.runtime.n.arrival_tape(seed,flow,600,lanes=3)
    horizon=target['t']+6 if target else 606.
    with ExitStack() as stack:
        stack.enter_context(patch.object(old,'WINDOWS',WINDOWS))
        stack.enter_context(patch.object(old.runtime,'demand',lambda case,s:tape))
        exp.patches(stack)
        raw=old.runtime.run('geometry_gap','steady_arrivals_600',seed,native,max_time=horizon)
    events=list(exp.events.values())
    inputs={'demand':raw['input_sha256']}
    for suffix in ('net.xml','rou.xml'):
        p,=native.glob('*.'+suffix)
        inputs[suffix]=old.sha(ElementTree.tostring(ElementTree.parse(p).getroot()))
    path=native/'samples.csv.gz'
    outcomes=old.label(path,events,{round(a[0]*10) for a in raw['collisions']+raw['teleports']})
    trajectories=old.trace(path,events)
    rear=rear_trace(path,events)
    for e in outcomes:
        a=e['window']
        for name,data in [('trace',trajectories[a]),('cap',exp.cap_calls[a]),('rear',rear[a])]:
            old.long.evaluate.write(out/f'{name}_{a}.csv.gz',data)
    old.long.write_json(out/'evidence.json',dict(tape=inputs,flow=flow,seed=seed,target=target,version=raw['version'],
        stop_s=raw['stop_s'],collisions=raw['collisions'],teleports=raw['teleports'],events=outcomes,screened=exp.screened))
