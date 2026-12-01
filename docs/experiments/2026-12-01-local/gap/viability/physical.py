"""Execute variable braking profiles in the same native pair/triple fixtures."""
import argparse
import json
import sys
from pathlib import Path

from braking import Situation,certify

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from sumo_trials import (Case, DT, TARGET, VARIANT, binary, csv_out, initial, lock_traci,
                         safety_gate, sense, state, write_routes)


def observe_plan(ego, rows, envelope):
    side = [(x,v) for x,y,v in rows if abs(y-3.3)<.25]
    f = [(x,v) for x,y,v in rows if x>0 and abs(y)<.25]
    b = [(x,v) for x,y,v in rows if x<=0 and abs(y)<.25]
    if len(side)!=1:
        return "unresolved",{}
    return certify(Situation(ego[2],side[0],min(f,default=None),max(b,default=None)),envelope)


def requested_speed(v,t,cert):
    if not cert.get("brakes"):
        return v
    h=float(cert["step"])
    loss=sum(float(b)*max(0.,min(h,t-i*h)) for i,b in enumerate(cert["brakes"]))
    return v-loss


def simulate(conn,case,envelope,stress,trace):
    setup=initial(case)
    conn.simulationStep()
    states=state(conn)
    base=dict(case=case.name,bound=envelope,stress=stress)
    if set(states)!=set(setup):
        return dict(base,status="initial_insertion_unconfirmed")
    for key in states:
        conn.vehicle.setSpeedMode(key,31)
        conn.vehicle.setLaneChangeMode(key,512)
    r0=states["receiver"]
    pred,p=observe_plan(r0,sense(r0,states),envelope)
    first=last=center=None
    minimum=None
    minimum_own=None
    collisions=teleports=0
    prior_v={k:s[2] for k,s in states.items() if k!="receiver"}
    max_neighbor_acc=max_tracking_error=0.
    for i in range(81):
        t=round(i*DT,1)
        e,r=states["entrant"],states["receiver"]
        if t<=4:
            max_neighbor_acc=max(max_neighbor_acc,max(abs(states[k][2]-v)/DT for k,v in prior_v.items()))
            max_tracking_error=max(max_tracking_error,abs(requested_speed(r0[2],t,p)-r[2]))
        prior_v={k:s[2] for k,s in states.items() if k!="receiver"}
        gap=e[0]-r[0]
        if "leader" in states:
            gap=min(gap,states["leader"][0]-e[0])
        if 3<=t<=4:
            minimum=min(minimum,gap) if minimum is not None else gap
        own=([states["leader"][0]-r[0]] if "leader" in states else [])+(
             [r[0]-states["follower"][0]] if "follower" in states else [])
        if t<=4 and own:
            minimum_own=min(own+([minimum_own] if minimum_own is not None else []))
        if center is None and abs(e[1]-TARGET)<.05 and abs(e[3])<.05:
            center=t
        trace.append(dict(**base,t=t,receiver_x=r[0],receiver_v=r[2],entrant_x=e[0],entrant_v=e[2],
                          entrant_y=e[1],entrant_vy=e[3],minimum_side=gap,
                          leader_x=states["leader"][0] if "leader" in states else None,
                          follower_x=states["follower"][0] if "follower" in states else None))
        if i==80:
            break
        for key,(_,_,v) in setup.items():
            if key=="receiver":
                v=requested_speed(r0[2],t+DT,p)
            elif stress=="bounded":
                v+=(-.5 if key in ("entrant","leader") else .5)*min(4.,t+DT)
            elif key=="entrant" and t>=.5:
                if case.disturbance=="brake":
                    v-=min(4.,2*(t+DT-.5))
                if case.disturbance=="accelerate":
                    v+=min(6.4,3.2*(t+DT-.5))
            conn.vehicle.setSpeed(key,v)
        if (t<=3 and center is None and abs(e[1]-4.95)<.05 and
            (last is None or t-last>=1.-1e-9) and safety_gate(e,sense(e,states))):
            conn.vehicle.changeLane("entrant",0,1.)
            last=t
            if first is None:
                first=t
        conn.simulationStep()
        collisions+=len(conn.simulation.getCollidingVehiclesIDList())>0
        teleports+=len(conn.simulation.getStartingTeleportIDList())
        states=state(conn)
        if set(states)!=set(setup):
            return dict(base,status="physical_state_unconfirmed")
    return dict(base,status="observed",prediction=pred,first_request=first,centered=center,
                min_3_4=round(minimum,6),min_own=round(minimum_own,6) if minimum_own is not None else None,
                measured_slot=minimum>=8.-1e-6,confirmed=center is not None and not(collisions or teleports),
                max_neighbor_abs_acc=round(max_neighbor_acc,6),max_receiver_speed_error=round(max_tracking_error,6),
                collisions=collisions,teleports=teleports)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    output=parser.parse_args().output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    prior=json.loads((HERE.parent/"main-results/manifest.json").read_text(encoding="utf-8"))
    cases=[Case(**c) for c in prior["cases"]]
    options=["-n",str(VARIANT/"scenarios/formation/straight_2.net.xml"),"-r",str(output/"case.rou.xml"),
             "--step-length",".1","--lanechange.duration","1","--time-to-teleport","-1",
             "--collision.action","warn","--collision.mingap-factor","0","--seed","271",
             "--no-step-log","true","--duration-log.disable","true"]
    configurations=[(c,b,"original") for c in cases for b in (0,.5)]
    configurations.extend((c,b,"bounded") for c in cases
        if c.name in ("grid_v18_d5","entire_slot_short_mid","same_lane_rear_free") for b in (0,.5))
    traci=lock_traci()
    conn=None
    rows,trace=[],[]
    try:
        for case,b,stress in configurations:
            write_routes(output/"case.rou.xml",initial(case))
            if conn is None:
                traci.start([binary("sumo"),*options],label="gap_viability")
                conn=traci.getConnection("gap_viability")
                (output/"manifest.json").write_text(json.dumps(dict(version=conn.getVersion(),
                    options=options,physical=prior["physical"],cases=[(c.name,b,s) for c,b,s in configurations]),
                    indent=2),encoding="utf-8")
            else:
                conn.load(options)
            rows.append(simulate(conn,case,b,stress,trace))
    finally:
        if conn is not None:
            conn.close()
        csv_out(output/"outcomes.csv",rows)
        csv_out(output/"trajectory.csv",trace)
    print(f"native SUMO runs {len(rows)}, physical frames {len(trace)}")


if __name__=="__main__":
    main()
