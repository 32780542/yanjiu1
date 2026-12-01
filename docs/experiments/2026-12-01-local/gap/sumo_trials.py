"""Paired physical trials. Run with Python -B and the project's SUMO_HOME."""
import argparse
import csv
import json
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, asdict
from pathlib import Path

from local_gap import Body, plan_gap

HERE = Path(__file__).resolve().parent
VARIANT = HERE.parents[3] / "variants/phase5g_pure_formation"
sys.path.insert(0, str(VARIANT))
from experiments.native_sumo import PHYSICAL
from research.common import binary, lock_traci

DT = .1
PREP = 3.
END = 4.
TARGET = 1.65


@dataclass(frozen=True)
class Case:
    name: str
    speed: float
    entrant_dx: float
    entrant_dv: float = 0.
    leader_dx: float | None = None
    leader_dv: float = 0.
    follower_dx: float | None = None
    follower_dv: float = 0.
    disturbance: str = ""


CASES = [
    *(Case(f"grid_v{v}_d{x}", v, x) for v in (8, 18, 28.8) for x in (0, 2, 5, 7, 10)),
    Case("speed_floor", 2, 2),
    Case("too_far_even_early_brake", 18, -3),
    Case("ahead_faster", 18, 2, 2),
    Case("ahead_slower", 18, 5, -1.5),
    Case("same_lane_front_free", 18, 3, leader_dx=24),
    Case("entire_slot_short_slow", 8, 3, leader_dx=13),
    Case("entire_slot_short_mid", 18, 3, leader_dx=13),
    Case("same_lane_front_tight", 18, 3, leader_dx=17, leader_dv=-2.5),
    Case("same_lane_rear_free", 18, 3, follower_dx=-26),
    Case("same_lane_rear_tight", 18, 3, follower_dx=-11),
    Case("unseen_entrant_brake", 18, 5, disturbance="brake"),
    Case("unseen_entrant_accel", 18, 0, disturbance="accelerate"),
    Case("entry_native_headway", 28.8, 3, leader_dx=12.5),
]


def initial(case):
    setup = {"receiver": (0, 300., case.speed),
             "entrant": (1, 300+case.entrant_dx, case.speed+case.entrant_dv)}
    for name in ("leader", "follower"):
        dx = getattr(case, name+"_dx")
        if dx is not None:
            setup[name] = (0, 300+dx, case.speed+getattr(case, name+"_dv"))
    return setup


def write_routes(path, setup, edges="upstream"):
    routes = ET.Element("routes")
    ET.SubElement(routes, "vType", id="local", **{k: str(v) for k, v in PHYSICAL.items()})
    ET.SubElement(routes, "route", id="road", edges=edges)
    for key, (lane, x, v) in sorted(setup.items(), key=lambda row: -row[1][1]):
        ET.SubElement(routes, "vehicle", id=key, type="local", route="road", depart="0",
                      departLane=str(lane), departPos=str(x), departSpeed=str(v))
    ET.ElementTree(routes).write(path, encoding="utf-8", xml_declaration=True)


def state(conn):
    # Simulator adapter and offline recorder can name actors. Controllers below
    # receive only filtered geometric tuples from each vehicle's own snapshot.
    return {k: (*conn.vehicle.getPosition(k), conn.vehicle.getSpeed(k),
                conn.vehicle.getLateralSpeed(k)) for k in conn.vehicle.getIDList()}


def sense(ego, states):
    x, y, speed, _ = ego
    return [(ox-x, oy-y, ov) for other in states.values() if other is not ego
            for ox, oy, ov, _ in [other] if -100 <= ox-x <= 200]


def predict(speed, observed, terminal_only=False):
    # Test scene has exactly one visible adjacent car approaching the merge.
    side = [Body(dx, v) for dx, dy, v in observed if abs(dy-3.3) < .25]
    forward = [Body(dx, v) for dx, dy, v in observed if dx > 0 and abs(dy) < .25]
    backward = [Body(dx, v) for dx, dy, v in observed if dx <= 0 and abs(dy) < .25]
    if len(side) != 1:
        raise ValueError("Controlled case requires one observable adjacent candidate")
    return plan_gap(speed, side[0], min(forward, key=lambda z:z.dx, default=None),
                    max(backward, key=lambda z:z.dx, default=None), terminal_only=terminal_only)


def safety_gate(ego, observed, target=TARGET):
    _, y, v, _ = ego
    for gap, dy, other_speed in observed:
        if abs(y+dy-target) < 3.3/2 + PHYSICAL["width"]/2:
            future = gap + other_speed-v
            if gap*future <= 0 or min(abs(gap), abs(future)) < 8.-1e-9:
                return False
    return True


def run_one(conn, case, mode, trace):
    setup = initial(case)
    conn.simulationStep()
    s = state(conn)
    result = dict(case=case.name, mode=mode, speed=case.speed, initial_dx=case.entrant_dx,
                  present=len(s), expected=len(setup))
    if set(s) != set(setup):
        return dict(result, status="initial_insertion_unconfirmed")
    for key in setup:
        conn.vehicle.setSpeedMode(key, 31)
        conn.vehicle.setLaneChangeMode(key, 512)
    observed = sense(s["receiver"], s)
    p = predict(s["receiver"][2], observed)
    pt = predict(s["receiver"][2], observed, True)
    first_request = last_request = centered = None
    last_request_states = set()
    collisions = teleports = 0
    slot = []
    min_follow = None
    min_acc = 0.
    past_speed = s["receiver"][2]
    first_motion = None
    actual_slot = []
    for tick in range(81):
        t = round(DT*tick, 1)
        r, e = s["receiver"], s["entrant"]
        # Offline identity-based measurements, never returned to the controller.
        entrant_rear = e[0]-r[0]
        entrant_front = s["leader"][0]-e[0] if "leader" in s else None
        if PREP <= t <= END:
            slot.append(min(entrant_rear, entrant_front if entrant_front is not None else 1e6))
        following = ([s["leader"][0]-r[0]] if "leader" in s else []) + (
                    [r[0]-s["follower"][0]] if "follower" in s else [])
        if following and t <= END:
            min_follow = min(following + ([min_follow] if min_follow is not None else []))
        if t <= END:
            min_acc = min(min_acc, (r[2]-past_speed)/DT)
        past_speed = r[2]
        if centered is None and abs(e[1]-TARGET) < .05 and abs(e[3]) < .05:
            centered = t
        if first_motion is None and abs(e[1]-4.95) > .01:
            first_motion = t
        if first_motion is not None and (centered is None or t == centered):
            actual_slot.append(min(entrant_rear, entrant_front if entrant_front is not None else 1e6))
        trace.append(dict(case=case.name, mode=mode, t=t, receiver_x=r[0], receiver_v=r[2],
                          entrant_x=e[0], entrant_y=e[1], entrant_v=e[2], entrant_vy=e[3],
                          front_dx=entrant_front, rear_dx=entrant_rear,
                          receiver_follower_dx=r[0]-s["follower"][0] if "follower" in s else None))
        if tick == 80:
            break
        for key, (_, _, v0) in setup.items():
            speed = v0
            if key == "receiver" and mode == "active" and p.feasible:
                speed = p.speed_at(t+DT)
            if key == "receiver" and mode == "terminal" and pt.feasible:
                speed = pt.speed_at(t+DT)
            if key == "receiver" and mode == "pulse":
                # Explicit counterexample to infeasibility outside the
                # constant-over-preparation control family, for a free pair.
                speed = max(0., v0-min(4.5, 2.*(t+DT)))
            if key == "entrant" and t >= .5:
                if case.disturbance == "brake":
                    speed -= min(4., 2.*(t+DT-.5))
                if case.disturbance == "accelerate":
                    speed += min(6.4, 3.2*(t+DT-.5))
            conn.vehicle.setSpeed(key, speed)
        # Independent entrant may try as soon as visible front/rear constraints
        # allow. The common deadline T is a scenario observation window.
        if (t <= PREP and centered is None and abs(e[1]-4.95) < .05
                and (last_request is None or t-last_request >= 1.-1e-9)
                and safety_gate(e, sense(e, s))):
            conn.vehicle.changeLane("entrant", 0, 1.)
            if first_request is None:
                first_request = t
            last_request = t
        conn.simulationStep()
        if last_request is not None and t-last_request < 1:
            # Offline diagnostic after the simulator processes the lane request.
            raw, influenced = conn.vehicle.getLaneChangeStatePretty("entrant", -1)
            if influenced:
                last_request_states.add("|".join(influenced))
        collisions += len(conn.simulation.getCollidingVehiclesIDList()) > 0
        teleports += len(conn.simulation.getStartingTeleportIDList())
        s = state(conn)
        if set(s) != set(setup):
            return dict(result, status="physical_state_unconfirmed", collisions=collisions, teleports=teleports)
    hit = centered is not None and collisions == 0 and teleports == 0
    return dict(result, status="observed", feasible=p.feasible, reason=p.reason,
                terminal_feasible=pt.feasible, terminal_brake=round(pt.brake,6),
                requested_brake=round({"active":p.brake, "terminal":pt.brake, "pulse":2.}.get(mode, 0.),6),
                min_observed_slot=round(min(slot),5), realized_slot=min(slot)>=8.-1e-6,
                min_own_frontrear=round(min_follow,5) if min_follow is not None else None,
                min_receiver_acc=round(min_acc,5), first_request=first_request,
                centered=centered, physical_merge=hit, first_motion=first_motion,
                min_measured_moving_slot=round(min(actual_slot),5) if actual_slot else None,
                request_states=";".join(sorted(last_request_states)),
                collisions=collisions, teleports=teleports)


def csv_out(path, rows):
    with path.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--pulse", action="store_true", help="Only the parallel-pair early braking counterexample")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    net = VARIANT / "scenarios/formation/straight_2.net.xml"
    traci = lock_traci()
    rows, trace = [], []
    route = output / "case.rou.xml"
    options = ["-n", str(net), "-r", str(route), "--step-length", ".1", "--lanechange.duration", "1",
               "--time-to-teleport", "-1", "--collision.action", "warn", "--collision.mingap-factor", "0",
               "--seed", "271", "--no-step-log", "true", "--duration-log.disable", "true",
               "--error-log", str(output/"sumo_warnings.log")]
    conn = None
    try:
        cases = [c for c in CASES if c.name.startswith("grid_") and c.entrant_dx == 0] if args.pulse else CASES
        for case in cases:
            for mode in (("pulse",) if args.pulse else ("safety_only", "terminal", "active")):
                write_routes(route, initial(case))
                if conn is None:
                    traci.start([binary("sumo"), *options], label="local_gap")
                    conn = traci.getConnection("local_gap")
                    (output/"manifest.json").write_text(json.dumps(dict(
                        version=conn.getVersion(), physical=PHYSICAL, cases=[asdict(c) for c in cases],
                        options=options), indent=2), encoding="utf-8")
                else:
                    conn.load(options)
                rows.append(run_one(conn, case, mode, trace))
    finally:
        if conn is not None:
            conn.close()
        csv_out(output/"outcomes.csv", rows)
        csv_out(output/"trajectory.csv", trace)
    print(f"{len(rows)} physical runs, {len(trace)} frames")


if __name__ == "__main__":
    main()
