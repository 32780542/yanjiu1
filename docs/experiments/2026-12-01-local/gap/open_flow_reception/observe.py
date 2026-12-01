"""Read-only instrumentation around the frozen receiving-speed function."""
from collections import Counter,defaultdict
from itertools import groupby
import csv
import gzip
import sys


def hooks(runtime,policy):
    base=runtime.n.LocalTracks
    original=policy.receiving_speed
    calls=Counter()
    starts=[]
    adapter={}

    class LogTracks(base):
        def observe(self,ego_id,*args):
            observation=super().observe(ego_id,*args)
            adapter["receiver"]=ego_id
            adapter["private"]=self.tracks[ego_id]
            return observation

    def observe(ego,rows,group,target,own):
        # The original function makes the choice. Only Python's return event is
        # observed, so the policy never gets the recorder's simulation IDs.
        if ego.time<own.gap_until:
            response=original(ego,rows,group,target,own)
            calls[response[1]]+=1
            return response
        captured={}
        def listener(frame,event,value):
            if frame.f_code is original.__code__ and event=="return" and value and value[1]=="gap_start":
                captured.update({k:frame.f_locals[k] for k in ("entrant","lead","rear","plan")})
        previous=sys.getprofile()
        sys.setprofile(listener)
        try:
            response=original(ego,rows,group,target,own)
        finally:
            sys.setprofile(previous)
        calls[response[1]]+=1
        if response[1]=="gap_start":
            by_track={v:k for k,v in adapter["private"].items()}
            def identity(obj):
                return by_track.get(obj.track) if obj is not None else None
            e=captured.get("entrant")
            parent=sys._getframe(1)
            prior=float(parent.f_locals["speed"]) if parent.f_code is policy.matched.__code__ else None
            safety=policy.r.safe_speed(ego,rows)
            starts.append(dict(t=ego.time,r=adapter["receiver"],e=identity(e),
                f=identity(captured.get("lead")),b=identity(captured.get("rear")),
                source=e.lane if e else None,target=ego.lane,initial_dx=e.x-ego.x if e else None,
                initial_x=ego.x,ego_v=ego.speed,entrant_v=e.speed if e else None,brake=own.gap_brake,
                first_cap=response[0],prior_speed=prior,safety_speed=safety,
                lowers_first_command=prior is not None and response[0]<min(prior,safety)-1e-9))
        return response
    return LogTracks,observe,calls,starts


def label(path,starts,safety):
    if not starts:
        return []
    by_tick=defaultdict(list)
    for i,r in enumerate(starts):
        by_tick[round(r["t"]*10)].append(i)
    active={}
    done={}
    def finish(i,result):
        row=active.pop(i)
        row["outcome"]=result
        row["strict"]=result=="strict"
        done[i]=row
    with gzip.open(path,"rt",encoding="utf8") as f:
        for t,block in groupby(csv.DictReader(f),key=lambda row:round(float(row["t"])*10)):
            for i in by_tick[t]:
                r=starts[i]
                active[i]=dict(r,motion=None,center=None,ahead_at_center=None,min_rear=None,min_other=None,
                    direct_throughout=True,r_occupies=True,all_clear=True)
            if not active:
                continue
            states={r["id"]:(float(r["x"]),float(r["y"]),float(r["vy"])) for r in block}
            for i,row in list(active.items()):
                dt=round(t-10*row["t"])
                if not row["e"] or row["r"] not in states or row["e"] not in states:
                    finish(i,"unknown_identity_or_track")
                    continue
                ex,ey,evy=states[row["e"]]
                rx,ry,_=states[row["r"]]
                cy=(row["target"]+.5)*3.3
                sy=(row["source"]+.5)*3.3
                sign=1 if cy>sy else -1
                if dt==0:
                    assert abs(ex-rx-row["initial_dx"])<2e-6
                    if abs(ey-sy)>.05 or abs(evy)>=.05:
                        finish(i,"already_moving")
                        continue
                if row["motion"] is None:
                    if (ey-sy)*sign<-.05 or evy*sign<-.05:
                        finish(i,"wrong_direction")
                        continue
                    if (ey-sy)*sign>.05 or evy*sign>=.05:
                        row["motion"]=t/10
                if row["motion"] is not None:
                    own_gap=ex-rx
                    row["min_rear"]=min(row["min_rear"],own_gap) if row["min_rear"] is not None else own_gap
                    other=[v[0] for key,v in states.items() if key not in (row["e"],row["r"]) and abs(v[1]-cy)<2.55]
                    if other:
                        closest=min(abs(ex-x) for x in other)
                        row["min_other"]=min(row["min_other"],closest) if row["min_other"] is not None else closest
                    row["direct_throughout"] &= own_gap>0 and not any(rx-1e-6<=x<=ex+1e-6 for x in other)
                    row["r_occupies"] &= abs(ry-cy)<2.55
                    row["all_clear"] &= own_gap>=8.-1e-6 and (row["min_other"] is None or row["min_other"]>=8.-1e-6)
                    if abs(ey-cy)<.05 and abs(evy)<.05:
                        row["center"]=t/10
                        row["ahead_at_center"]=own_gap>0
                        safe=not any(round(row["t"]*10)<=u<=t for u in safety)
                        strict=row["all_clear"] and row["r_occupies"] and row["direct_throughout"] and safe
                        finish(i,"strict" if strict else "centered_but_not_strict")
                        continue
                    if abs(ey-sy)<.05 and abs(evy)<.05:
                        finish(i,"aborted_to_source")
                        continue
                if dt>=60:
                    finish(i,"no_completion_by_6s")
    for i in list(active):
        finish(i,"unknown_early_stop")
    assert len(done)==len(starts)
    return [done[i] for i in range(len(starts))]
