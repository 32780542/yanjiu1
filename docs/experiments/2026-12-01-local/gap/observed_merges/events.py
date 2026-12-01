"""Find genuine lane-label transitions and identify their actual local receivers."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from collections import Counter,defaultdict
from pathlib import Path
from typing import NamedTuple

HERE=Path(__file__).resolve().parent
FOOT=.3048


class Car(NamedTuple):
    x:float
    v:float
    lane:int
    cls:int


def load(folder):
    frames=defaultdict(dict)
    bad=set()
    counts=Counter()
    for p in sorted(folder.glob("*.csv.gz")):
        with gzip.open(p,"rt",encoding="utf8") as f:
            for row in csv.DictReader(f):
                counts["raw"]+=1
                t=int(row["global_time"])
                i=int(row["vehicle_id"])
                c=Car(float(row["local_y"])*FOOT,float(row["v_vel"])*FOOT,int(row["lane_id"]),int(row["v_class"]))
                if i in frames[t]:
                    counts["duplicates"]+=1
                    if frames[t][i]!=c:
                        bad.add((t,i))
                frames[t][i]=c
    for t,i in bad:
        del frames[t][i]
    counts["conflicts"]=len(bad)
    counts["frames"]=len(frames)
    return frames,counts


class Unknown(Exception):
    pass


def need(ok,reason):
    if not ok:
        raise Unknown(reason)


def neighbor(frame,e,excluded,lane,sign,limit=float("inf")):
    ordered=[]
    for i,c in frame.items():
        if i!=excluded and c.lane==lane:
            gap=(c.x-e.x)*sign
            if gap==0:
                raise Unknown("ambiguous_equal_front_positions")
            if 0<gap<=limit:
                ordered.append((gap,i))
    ordered.sort()
    if len(ordered)>=2 and ordered[0][0]==ordered[1][0]:
        raise Unknown("ambiguous_neighbor_tie")
    return ordered[0][1] if ordered else None


def identify(frames,t,e,previous,row):
    frame=frames[t]
    old=previous[1].lane
    target=frame[e].lane
    o=t-3000
    need(previous[0]==t-100,"transition_crosses_missing_tick")
    need(frame[e].cls==2,"nonpassenger_entrant")
    need(old in range(1,6) and target in range(1,6) and abs(old-target)==1,"not_adjacent_mainline")

    def read(tick,i,fail):
        c=frames.get(tick,{}).get(i)
        need(c is not None,fail)
        need(math.isfinite(c.x) and 0<=c.v<=33.3,"invalid_position_or_speed")
        return c

    for tick in range(t-1000,t+1001,100):
        c=read(tick,e,"event_stability_track_missing")
        need(c.lane==(old if tick<t else target),"lane_not_stable_1s_each_side")
    row["stable_event"]=True
    for tick in range(o,t,100):
        c=read(tick,e,"entrant_not_observable_at_3s")
        need(c.lane==old,"entrant_changed_again_within_3s")
    r=neighbor(frame,frame[e],e,target,-1)
    need(r is not None,"no_observed_target_rear")
    row["event_receiver"]=r
    need(frame[r].cls==2,"nonpassenger_receiver")
    for tick in range(o,t+501,100):
        c=read(tick,e,"missing_entrant_during_association")
        fr=frames[tick]
        rr=read(tick,r,"receiver_track_missing")
        need(rr.lane==target and neighbor(fr,c,e,target,-1)==r,"direct_receiver_changed_or_not_in_target_lane")
    for tick in range(t+600,t+1001,100):
        rr=read(tick,r,"receiver_track_missing")
        need(rr.lane==target,"receiver_left_target_lane")
    start=frames[o]
    dx=start[e].x-start[r].x
    need(0<dx<=200,"receiver_cannot_see_entrant")
    row["local_target_matched"]=True
    row["initial_gap"]=dx
    roles={"receiver":r,"entrant":e}
    for role,sign,limit in (("leader",1,200),("follower",-1,100)):
        i=neighbor(start,start[r],r,target,sign,limit)
        if i is not None:
            need(start[i].cls==2,"nonpassenger_visible_"+role)
            roles[role]=i

    trace=[]
    flags=set()
    for role,i in roles.items():
        last=None
        for tick in range(-10,1 if role=="receiver" else 61):
            c=read(o+tick*100,i,"required_"+role+"_playback_or_history_missing")
            if tick>=0 and role in ("leader","follower") and c.lane!=target:
                flags.add("source_neighbor_left_target_lane")
            if tick>0 and last is not None and abs(c.v-last.v)/.1>4.5+1e-9:
                flags.add("recorded_abs_accel_above_4.5")
            trace.append(dict(case=row["case"],role=role,tick=tick,front_x=c.x,speed=c.v,lane=c.lane))
            last=c
    source_rear=[]
    source_front=[]
    for tick in range(t,t+1001,100):
        fr=frames[tick]
        source_rear.append(fr[e].x-fr[r].x)
        f=neighbor(fr,fr[e],e,target,1)
        if f is not None:
            source_front.append(fr[f].x-fr[e].x)
    row.update(roles=roles,flags="|".join(sorted(flags)),source_min_rear=min(source_rear),
               source_min_front=min(source_front) if source_front else None,
               source_front_frames=len(source_front))
    return trace


def window(folder):
    frames,quality=load(folder)
    switches=[]
    last={}
    for t,frame in sorted(frames.items()):
        for i,c in frame.items():
            if i in last and last[i][1].lane!=c.lane:
                switches.append((t,i,last[i]))
            last[i]=(t,c)
    rows=[]
    traces=[]
    used=set()
    for t,e,previous in sorted(switches):
        row=dict(case=f"{folder.name}-{t}-{e}",window=int(folder.name),tau=t,entrant=e,
                 old_lane=previous[1].lane,target_lane=frames[t][e].lane)
        try:
            data=identify(frames,t,e,previous,row)
            row["quality_eligible"]=True
            roles=set(row["roles"].values())
            need(used.isdisjoint(roles),"prior_selected_driver_overlap")
            used.update(roles)
            traces.extend(data)
            row["status"]="ready"
        except Unknown as err:
            row["status"]=str(err)
        rows.append(row)
    quality.update(switch_candidates=len(rows),qualified=sum(bool(r.get("quality_eligible")) for r in rows),
                   retained=sum(r["status"]=="ready" for r in rows))
    return rows,traces,quality


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("cache",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    ledger=[]
    trace=[]
    overview={}
    for w in ("960","1860"):
        rows,pts,stats=window(args.cache/w)
        ledger.extend(rows)
        trace.extend(pts)
        overview[w]=dict(stats,exclusive_reasons=dict(Counter(r["status"] for r in rows)))
    (args.output/"cases.json").write_text(json.dumps(ledger,indent=2),encoding="utf-8")
    (args.output/"selection.json").write_text(json.dumps(dict(windows=overview,protocol_sha256=
        hashlib.sha256((HERE/"protocol.json").read_bytes()).hexdigest()),indent=2),encoding="utf-8")
    with gzip.open(args.output/"source_tracks.csv.gz","wt",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=("case","role","tick","front_x","speed","lane"))
        w.writeheader()
        w.writerows(trace)
    print(json.dumps(overview))


if __name__=="__main__":
    main()
