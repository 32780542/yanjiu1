"""Exact from-zero replays and an actuator gate for one original receive episode."""
from collections import defaultdict
from contextlib import ExitStack
import csv
from dataclasses import asdict, is_dataclass
from functools import lru_cache
import gzip
import hashlib
from itertools import groupby
import json
from pathlib import Path
import struct
import sys
from unittest.mock import patch
from xml.etree import ElementTree

HERE=Path(__file__).resolve().parent
LOCAL=HERE.parents[1]
sys.path.insert(0,str(LOCAL/'corridor/open_flow/long_validation'))
import long_runs as long
runtime=long.short.runtime
import policy
sys.path.append(str(HERE.parent/'open_flow_reception'))
from observe import label

WINDOWS=((60,120),(240,300),(420,480))
STATE=struct.Struct('!d d d i d d d d')


def canonical(value):
    def convert(obj):
        if is_dataclass(obj):
            return asdict(obj)
        if isinstance(obj, (set, frozenset)):
            return sorted(obj)
        raise TypeError(type(obj).__name__)
    return json.dumps(value,default=convert,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


@lru_cache(maxsize=16000)
def text_bytes(value):
    raw=value.encode('utf-8')
    return struct.pack('!I',len(raw))+raw


class Experiment:
    def __init__(self, target=None):
        self.target=target
        self.world=hashlib.sha256()
        self.commands=hashlib.sha256()
        self.vehicle_frames=self.frames=self.actions=0
        self.current_hash=''
        self.current_states=0
        self.time=0.
        self.receiver=None
        self.events={}
        self.cap_calls=defaultdict(list)

    def record_frame(self,now,cars,states):
        h=hashlib.sha256()
        h.update(struct.pack('!dI',now,len(states)))
        for key in sorted(states):
            s,c=states[key],cars[key]
            h.update(text_bytes(key));h.update(text_bytes(c['edge']))
            h.update(STATE.pack(s.x,s.y,s.speed,s.lane,s.vy,s.acceleration,c['lane_x'],c['lane_y']))
        self.world.update(h.digest())
        self.current_hash=h.hexdigest()
        self.time=now
        self.current_states=len(states)
        self.vehicle_frames+=len(states)
        self.frames+=1

    def record_actual(self,name,ident,values):
        self.commands.update(struct.pack('!d',self.time)+text_bytes(name)+text_bytes(ident))
        self.commands.update(struct.pack('!'+len(values)*'d',*values))
        self.actions+=1

    def window(self,now):
        return next((lo for lo,hi in WINDOWS if lo<=now<hi and lo not in self.events
                     and (self.target is None or self.target['window']==lo)),None)

    def snapshot(self,ego,rows,group,target,prior,original_mem,frame,entrant,cap,safety,own):
        native=frame.f_back.f_locals
        tracks=native['track']
        lookup={i:k for k,i in tracks.tracks[self.receiver].items()}
        r=self.receiver
        e=lookup.get(entrant.track)
        state=dict(world_prefix_sha256=self.world.hexdigest(),trigger_state_sha256=self.current_hash,
                   issued_prefix_sha256=self.commands.hexdigest(),frames=self.frames,vehicle_frames=self.vehicle_frames,
                   vehicle_count=self.current_states,issued=self.actions,
                   driver_memories_sha256=sha(canonical([native['own'],original_mem])),
                   tracks_sha256=sha(canonical([tracks.tracks,tracks.next_tracks])),
                   pending_departed_arrived_sha256=sha(canonical([native[k] for k in ('attempts','entered','arrived')])),
                   focal_input_sha256=sha(canonical([ego,rows,group,target,frame.f_locals['road'],prior,cap,safety])))
        return dict(t=ego.time,e=e,r=r,source=entrant.lane,target=ego.lane,initial_dx=entrant.x-ego.x,
                    brake=own.gap_brake,first_cap=cap,prior_speed=prior,safety_speed=safety,
                    lowers_first_command=cap<min(prior,safety)-1e-9,equivalence=state)

    def patches(self,stack):
        experiment=self
        original_tracks=runtime.n.LocalTracks
        class DriverTracks(original_tracks):
            def observe(self,ego_id,*args):
                experiment.receiver=ego_id
                return super().observe(ego_id,*args)
        class Recorder(long.short.OpenRecorder):
            def tick(self,now,cars):
                experiment.record_frame(now,cars,sys._getframe(1).f_locals['states'])
                return super().tick(now,cars)
        original=policy.receiving_speed
        def receive(ego,rows,group,target,own):
            anchor=experiment.window(ego.time)
            captured=[]
            before=(own.gap_start,own.gap_until,own.gap_initial_speed,own.gap_brake)
            if anchor is not None and ego.time>=own.gap_until:
                def inspect(frame,event,value):
                    if frame.f_code is original.__code__ and event=='return' and value[1]=='gap_start':
                        captured.append(frame.f_locals['entrant'])
                previous=sys.getprofile()
                sys.setprofile(inspect)
                try:
                    cap,reason=original(ego,rows,group,target,own)
                finally:
                    sys.setprofile(previous)
            else:
                cap,reason=original(ego,rows,group,target,own)
            if captured:
                frame=sys._getframe(1)
                assert frame.f_code is policy.matched.__code__
                prior=frame.f_locals['speed']
                event=experiment.snapshot(ego,rows,group,target,prior,before,frame,captured[0],cap,policy.r.safe_speed(ego,rows),own)
                event['window']=anchor
                experiment.events[anchor]=event
            if reason in ('gap_start','gap_hold'):
                selected=next((e for e in experiment.events.values() if e['r']==experiment.receiver
                               and abs(e['t']-own.gap_start)<1e-9),None)
                if selected is not None:
                    omit=experiment.target is not None and all(selected[k]==experiment.target[k] for k in ('window','t','e','r'))
                    base=min(sys._getframe(1).f_locals['speed'],policy.r.safe_speed(ego,rows))
                    applied=base if omit else min(base,cap)
                    experiment.cap_calls[selected['window']].append(dict(t=ego.time,reason=reason,cap=cap,
                         other_speed=base,applied_speed=applied,omitted=omit,binding=cap<base-1e-9))
                    if omit:
                        return policy.r.MAX_SPEED,reason
            return cap,reason
        vehicle_domain=type(runtime.n.lock_traci().vehicle)
        for name in ('setSpeed','changeLane','setSpeedMode','setLaneChangeMode'):
            original_method=getattr(vehicle_domain,name)
            def make_wrapper(f,kind):
                def invoke(domain,vehicle,*values):
                    experiment.record_actual(kind,vehicle,values)
                    return f(domain,vehicle,*values)
                return invoke
            stack.enter_context(patch.object(vehicle_domain,name,make_wrapper(original_method,name)))
        stack.enter_context(patch.object(runtime.n,'LocalTracks',DriverTracks))
        stack.enter_context(patch.object(runtime,'Recorder',Recorder))
        stack.enter_context(patch.object(policy,'receiving_speed',receive))


def trace(path,events):
    views={e['window']:[] for e in events}
    with gzip.open(path,'rt',encoding='utf8') as f:
        for tick,block in groupby(csv.DictReader(f),lambda x:round(float(x['t'])*10)):
            at=[e for e in events if round(e['t']*10)<=tick<=round(e['t']*10)+60]
            if not at:
                continue
            states={r['id']:r for r in block}
            for e in at:
                row=dict(t=tick/10,window=e['window'])
                for prefix,key in [('r',e['r']),('e',e['e'])]:
                    s=states.get(key)
                    for field in ('x','y','speed','vy','lane'):
                        row[prefix+'_'+field]=s[field] if s else None
                if e['e'] in states:
                    x=float(states[e['e']]['x'])
                    cy=(e['target']+.5)*3.3
                    others=[(abs(float(s['x'])-x),k,float(s['x'])-x) for k,s in states.items()
                            if k not in (e['r'],e['e']) and abs(float(s['y'])-cy)<2.55]
                    ahead=min((o for o in others if o[2]>=0),default=None)
                    behind=min((o for o in others if o[2]<0),default=None)
                    for prefix,body in [('other_ahead',ahead),('other_behind',behind)]:
                        row[prefix+'_id']=body[1] if body else None
                        row[prefix+'_dx']=body[2] if body else None
                views[e['window']].append(row)
    return views


def run(flow,seed,out,native,target=None):
    exp=Experiment(target)
    tape=runtime.n.arrival_tape(seed,flow,600,lanes=3)
    horizon=target['t']+6 if target else 486.
    with ExitStack() as stack:
        stack.enter_context(patch.object(runtime,'demand',lambda case,s:tape))
        exp.patches(stack)
        raw=runtime.run('geometry_gap','steady_arrivals_600',seed,native,max_time=horizon)
    events=list(exp.events.values())
    inputs={'demand':raw['input_sha256']}
    for suffix in ('net.xml','rou.xml'):
        p,=native.glob('*.'+suffix)
        inputs[suffix]=sha(ElementTree.tostring(ElementTree.parse(p).getroot()))
    event_labels=label(native/'samples.csv.gz',events,{round(a[0]*10) for a in raw['collisions']+raw['teleports']})
    views=trace(native/'samples.csv.gz',events)
    for e in event_labels:
        anchor=e['window']
        long.evaluate.write(out/f'trace_{anchor}.csv.gz',views[anchor])
        long.evaluate.write(out/f'cap_{anchor}.csv.gz',exp.cap_calls[anchor])
    result=dict(tape=inputs,flow=flow,seed=seed,target=target,version=raw['version'],stop_s=raw['stop_s'],
                collisions=raw['collisions'],teleports=raw['teleports'],events=event_labels)
    long.write_json(out/'evidence.json',result)
