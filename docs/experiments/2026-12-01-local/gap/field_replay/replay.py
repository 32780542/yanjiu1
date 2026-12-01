"""Replay recorded speeds as environmental requests, independent of both controllers."""
import argparse
import csv
import gzip
import hashlib
import json
from collections import defaultdict
from math import sqrt
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent),str(HERE.parent/"viability")]
from sumo_trials import (DT,TARGET,VARIANT,binary,csv_out,lock_traci,predict,safety_gate,sense,state,write_routes)
from physical import observe_plan,requested_speed


def digest(o):
    return hashlib.sha256(json.dumps(o,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def run(conn,src,name,mode,trace):
    # Only this environment adapter reads the longitudinal playback table.
    x0,v0,l0=src["receiver"][0]
    setup={role:(int(role=="entrant"),300+seq[0][0]-x0,seq[0][1]) for role,seq in src.items()}
    result=dict(case=name,mode=mode,source_hash=digest({s:k for s,k in src.items()}))
    conn.simulationStep()
    states=state(conn)
    if set(states)!=set(setup):
        return dict(result,status="insertion_unconfirmed",present="|".join(sorted(states)))
    for key in states:
        conn.vehicle.setSpeedMode(key,31)
        conn.vehicle.setLaneChangeMode(key,512)
    initial={key:val for key,val in states.items()}
    result["initial_hash"]=digest(initial)
    result["initial_dx_error"]=max(abs((s[0]-initial["receiver"][0])-(src[k][0][0]-x0)) for k,s in states.items())
    result["initial_v_error"]=max(abs(s[2]-src[k][0][1]) for k,s in states.items())
    r0=states["receiver"]
    observed=sense(r0,states)
    if mode=="constant":
        p=predict(r0[2],observed)
        result["prediction"]=str(p.feasible)
        action=p.speed_at if p.feasible else lambda t:r0[2]
    elif mode=="variable":
        verdict,p=observe_plan(r0,observed,0)
        result["prediction"]=verdict
        action=lambda t: requested_speed(r0[2],t,p)
    else:
        result["prediction"]=""
        action=lambda t:r0[2]
    first=last=center=motion=None
    moving_min=scheduled_min=center_gap=None
    sq=error_max=dist_error=0.
    total=collisions=teleports=0
    for tick in range(61):
        t=round(DT*tick,1)
        e,r=states["entrant"],states["receiver"]
        egap=e[0]-r[0]
        clearance=egap
        if "leader" in states:
            clearance=min(clearance,states["leader"][0]-e[0])
        if "follower" in states:
            clearance=min(clearance,abs(e[0]-states["follower"][0]))
        if motion is None and abs(e[1]-4.95)>.01:
            motion=t
        if center is None and abs(e[1]-TARGET)<.05 and abs(e[3])<.05:
            center=t
            center_gap=egap
        if motion is not None and (center is None or center==t):
            moving_min=clearance if moving_min is None else min(clearance,moving_min)
        if 3<=t<=4:
            scheduled_min=clearance if scheduled_min is None else min(clearance,scheduled_min)
        for k,s in states.items():
            if k=="receiver":
                ref=action(t)
            else:
                field_x,ref,_=src[k][tick]
                if tick:
                    error=s[2]-ref
                    sq+=error*error
                    total+=1
                    error_max=max(error_max,abs(error))
                    dist_error=max(dist_error,abs((s[0]-initial[k][0])-(field_x-src[k][0][0])))
            trace.append(dict(case=name,mode=mode,t=t,role=k,x=round(s[0],6),y=round(s[1],6),
                              v=round(s[2],6),vy=round(s[3],6),v_request=round(ref,6)))
        if tick==60:
            break
        for k in states:
            v=action(t+DT) if k=="receiver" else src[k][tick+1][1]
            conn.vehicle.setSpeed(k,v)
        if (t<=3 and center is None and abs(e[1]-4.95)<.05
                and (last is None or t-last>=1.-1e-9) and safety_gate(e,sense(e,states))):
            conn.vehicle.changeLane("entrant",0,1.)
            last=t
            if first is None:
                first=t
        conn.simulationStep()
        collisions+=len(conn.simulation.getCollidingVehiclesIDList())>0
        teleports+=len(conn.simulation.getStartingTeleportIDList())
        states=state(conn)
        if set(states)!=set(setup):
            return dict(result,status="trajectory_unconfirmed",collisions=collisions,teleports=teleports)
    confirmed=center is not None and not(collisions or teleports)
    return dict(result,status="observed",first_request=first,first_motion=motion,center=center,
                centered=confirmed,center_gap=center_gap,min_motion_gap=moving_min,
                strict_ahead=confirmed and center_gap>=8-1e-6 and moving_min>=8-1e-6,
                min_scheduled_gap=scheduled_min,scheduled_clear=scheduled_min>=8-1e-6,
                external_v_rmse=sqrt(sq/total),external_v_max_error=error_max,
                external_max_position_drift=dist_error,collisions=collisions,teleports=teleports)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("selected",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    output=args.output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    tracks=defaultdict(lambda:defaultdict(dict))
    with gzip.open(args.selected/"source_tracks.csv.gz","rt",encoding="utf-8") as f:
        for r in csv.DictReader(f):
            tracks[r["case"]][r["role"]][int(r["tick"])]=(float(r["front_x"]),float(r["speed"]),int(r["lane"]))
    cases=json.loads((args.selected/"cases.json").read_text(encoding="utf-8"))
    route=output/"case.rou.xml"
    options=["-n",str(VARIANT/"scenarios/formation/straight_2.net.xml"),"-r",str(route),"--step-length",".1",
             "--lanechange.duration","1","--collision.action","warn","--collision.mingap-factor","0",
             "--time-to-teleport","-1","--seed","271","--no-step-log","true","--duration-log.disable","true"]
    traci=lock_traci()
    conn=None
    rows,trace=[],[]
    try:
        for c in cases:
            if c["status"]!="ready":
                continue
            src=tracks[c["case"]]
            x0=src["receiver"][0][0]
            setup={role:(int(role=="entrant"),300+s[0][0]-x0,s[0][1]) for role,s in src.items()}
            for mode in ("passive","constant","variable"):
                write_routes(route,setup)
                if conn is None:
                    traci.start([binary("sumo"),*options],label="local_field_replay")
                    conn=traci.getConnection("local_field_replay")
                    (output/"manifest.json").write_text(json.dumps(dict(version=conn.getVersion(),options=options,
                        selected_sha256=hashlib.sha256((args.selected/"source_tracks.csv.gz").read_bytes()).hexdigest()),
                        indent=2),encoding="utf-8")
                else:
                    conn.load(options)
                rows.append(run(conn,src,c["case"],mode,trace))
    finally:
        if conn is not None:
            conn.close()
        csv_out(output/"outcomes.csv",rows)
        with gzip.open(output/"trajectories.csv.gz","wt",encoding="utf-8",newline="") as f:
            w=csv.DictWriter(f,fieldnames=trace[0])
            w.writeheader()
            w.writerows(trace)
    print(f"{len(rows)} runs, {len(trace)} vehicle frames")


if __name__=="__main__":
    main()
