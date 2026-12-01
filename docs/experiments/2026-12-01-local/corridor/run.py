"""Headless or live SUMO 1.27.1, one physical corridor and one fixed cohort."""
import argparse
from collections import Counter
import csv
from dataclasses import replace
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path[:0] = [str(ROOT/'variants/phase5g_pure_formation'), str(HERE.parent/'cuts'),str(HERE.parent/'gap')]
if not os.environ.get('SUMO_HOME'):
    bundled = ROOT.parent/'SUMO/sumo-1.27.1'
    if bundled.is_dir():
        os.environ['SUMO_HOME'] = str(bundled)
from experiments import native_sumo as n
from noa import native_rules as rules
from measure import Recorder
from policy import Own, baseline, matched
from road import EDGES, build, demand, routes, visible_road


def write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+'\n',encoding='utf8')


def run(mode, case, seed, directory, *, gui=False, delay=25, max_time=160):
    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    tape = demand(case, seed)
    write(directory/'input.json', tape)
    net = build(directory)
    rou = routes(directory,tape)
    traci = n.lock_traci()
    tc = traci.constants
    variables = (tc.VAR_POSITION, tc.VAR_LANEPOSITION,tc.VAR_LANEPOSITION_LAT,tc.VAR_SPEED,
                 tc.VAR_SPEED_LAT,tc.VAR_ACCELERATION,tc.VAR_LANE_INDEX,tc.VAR_ROAD_ID)
    cmd = [n.binary('sumo-gui' if gui else 'sumo'), '-n', str(net), '-r',str(rou),
           '--step-length','.1','--lanechange.duration','1','--time-to-teleport','-1',
           '--collision.action','warn','--collision.mingap-factor','0','--collision.check-junctions',
           '--eager-insert','--no-step-log','--duration-log.disable','--seed',str(seed),
           '--error-log',str(directory/'sumo.log')]
    if gui:
        cmd.extend(['--start','--quit-on-end'])
    track = n.LocalTracks()
    make_memory, local_decision = Own, matched
    if mode == "preview":
        sys.path.insert(0, str(HERE.parent / "cuts" / "history"))
        from preview import PreviewMemory, decide_preview
        make_memory, local_decision = PreviewMemory, decide_preview
    own, attempts, entered, arrived = {}, {}, {}, {}
    reasons = Counter()
    recorder = Recorder([r['vehicle_id'] for r in tape],case.startswith('late'))
    first_closure, first_opening = {},{}
    offsets = {name:x0 for name,x0,_,_ in EDGES}
    label = 'corridor_'+uuid4().hex
    collisions, teleports = [], []
    view_initialized = False
    with (directory/'stdout.log').open('w') as out, gzip.open(directory/'samples.csv.gz','wt',newline='') as samples:
        w = csv.writer(samples)
        w.writerow(('t','id','edge','x','y','lane','speed','vy'))
        traci.start(cmd,label=label,doSwitch=False,stdout=out)
        conn = traci.getConnection(label)
        try:
            version = conn.getVersion()[1]
            for tick in range(1,round(max_time/.1)+1):
                conn.simulationStep()
                now = conn.simulation.getTime()
                for key in conn.simulation.getDepartedIDList():
                    conn.vehicle.setSpeedMode(key,31)
                    conn.vehicle.setLaneChangeMode(key,512)
                    conn.vehicle.subscribe(key,variables)
                    own[key] = make_memory()
                    entered[key] = now
                for key in conn.simulation.getArrivedIDList():
                    arrived[key] = now
                collisions.extend((now,c.collider,c.victim) for c in conn.simulation.getCollisions())
                teleports.extend((now,k) for k in conn.simulation.getStartingTeleportIDList())
                states, cars = {},{}
                for key, data in conn.vehicle.getAllSubscriptionResults().items():
                    if key in arrived:
                        continue
                    x,y = data[tc.VAR_POSITION]
                    lane = data[tc.VAR_LANE_INDEX]
                    edge = data[tc.VAR_ROAD_ID]
                    speed = data[tc.VAR_SPEED]
                    vy = data[tc.VAR_SPEED_LAT]
                    states[key] = n.PhysicalState(x,y,speed,lane,vy,data[tc.VAR_ACCELERATION],now)
                    cars[key] = dict(edge=edge,x=x,y=y,index=lane,v=speed,vy=vy,
                                     lane_x=offsets[edge]+data[tc.VAR_LANEPOSITION],
                                     lane_y=(lane+.5)*n.LANE_WIDTH+data[tc.VAR_LANEPOSITION_LAT])
                    w.writerow((now,key,edge,round(x,6),round(y,6),lane,round(speed,6),round(vy,6)))
                recorder.tick(now,cars)
                if collisions or teleports or len(arrived) == len(tape):
                    break
                if gui and states:
                    if not view_initialized:
                        front = max(s.x for s in states.values())
                        conn.gui.setBoundary('View #0', front-118,-29,front+40,40)
                        view_initialized = True
                    if delay:
                        time.sleep(delay / 1000.)
                ordered = sorted(states,key=lambda k:(states[k].x,states[k].y,states[k].speed))
                xs = [states[k].x for k in ordered]
                for key in ordered:
                    s = states[key]
                    ego, peers = track.observe(key,states,ordered,xs)
                    pending = n.active_lane_request(s,attempts.get(key),now)
                    if pending is None:
                        attempts.pop(key,None)
                    ego = replace(ego,pending_lane=pending)
                    road = visible_road(cars[key]['edge'],ego.x)
                    for sight,visible in [(first_closure,road.closure_x),(first_opening,road.opening_distance)]:
                        if visible is not None and key not in sight:
                            sight[key] = dict(t=now,x=ego.x,lane=ego.lane,
                                visible_counts=[sum(c.lane==j for c in (ego,*peers)) for j in range(3)])
                    if mode == 'baseline':
                        action = baseline(ego,peers,own[key],road)
                    else:
                        action = local_decision(ego,peers,own[key],road,use_gap=mode.endswith('_gap'),
                                                geometry=mode.startswith('geometry'))
                    reasons[action.reason] += 1
                    conn.vehicle.setSpeed(key,min(rules.safe_speed(ego,peers),action.speed))
                    if (action.lane is not None and action.lane != ego.lane and pending is None
                            and abs(s.vy) <= .05 and n.lane_request_is_safe(ego,peers,action.lane,road.lanes_here)):
                        conn.vehicle.changeLane(key,action.lane,1.)
                        attempts[key] = action.lane,now
        finally:
            conn.close()
    result = dict(mode=mode,case=case,seed=seed,version=version,entered=entered,arrived=arrived,
                  collisions=collisions,teleports=teleports,stop_s=now,action_ticks=dict(reasons),
                  first_closure=first_closure,first_opening=first_opening,
                  input_sha256=hashlib.sha256((directory/'input.json').read_bytes()).hexdigest(),
                  **recorder.summarize())
    write(directory/'result.json',result)
    print(json.dumps({k:result[k] for k in ('case','seed','mode','stop_s','first_1s_shape','collisions','teleports')}),flush=True)
    return result


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--mode',choices=['baseline','matched','matched_gap','geometry','geometry_gap','preview'],default='baseline')
    p.add_argument('--case',default='222',choices=['222','006','321','late006','late222'])
    p.add_argument('--seed',type=int,default=20)
    p.add_argument('--out',type=Path,default=None)
    p.add_argument('--gui',action='store_true')
    p.add_argument('--delay',type=int,default=25,help='GUI milliseconds per 0.1 s physical step')
    args=p.parse_args()
    run(args.mode,args.case,args.seed,args.out or ROOT/'tmp'/'corridor'/uuid4().hex[:10],gui=args.gui,delay=args.delay)
