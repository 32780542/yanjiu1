"""Real three-to-two road, horizon sweep and latest-start sensitivity."""
import argparse
import json
from pathlib import Path

from local_gap import Body, windows
from sumo_trials import DT, PHYSICAL, binary, csv_out, lock_traci, safety_gate, sense, state, write_routes
from experiments.native_sumo import build_network


def choices(speed, observed, visible_road_end):
    adjacent = [Body(dx, v) for dx, dy, v in observed if abs(dy-3.3) < .25]
    if len(adjacent) != 1 or adjacent[0].speed <= 0:
        return [], None
    # Visible forward road end is relative to the receiver. No clock or episode
    # deadline is passed in from the fixture.
    e = adjacent[0]
    remaining = (visible_road_end-e.dx)/e.speed
    return list(windows(speed, e, remaining)), remaining


def trial(conn, initial, mode, trace):
    conn.simulationStep()
    states = state(conn)
    if set(states) != set(initial):
        return dict(status="initial_insertion_unconfirmed", mode=mode)
    for key in states:
        conn.vehicle.setSpeedMode(key, 31)
        conn.vehicle.setLaneChangeMode(key, 512)
    r, e = states["r"], states["e"]
    ahead = 1000-r[0]
    # All fixture starting positions must be within the native 200 m visual range.
    if not 0 <= ahead <= 200:
        raise ValueError("Receiver cannot see the taper")
    ws, horizon = choices(r[2], sense(r, states), ahead)
    earliest = min(ws, key=lambda w:(w.merge_start,w.plan.brake)) if ws else None
    latest = min(ws, key=lambda w:(-w.wait,w.merge_start,w.plan.brake)) if ws else None
    chosen = {"early":earliest, "latest":latest, "safety_only":None}[mode]
    last_request = request = arrived = arrived_x = arrived_gap = stopped = None
    min_rv = r[2]
    collisions = teleports = 0
    speed, distance = r[2], 1000-e[0]
    for tick in range(round((horizon+8)/DT)+1):
        t = round(tick*DT, 1)
        r, e = states["r"], states["e"]
        gap = e[0]-r[0]
        trace.append(dict(mode=mode, horizon=round(horizon,4), speed=speed, t=t,
                          r_x=r[0], r_v=r[2], e_x=e[0], e_y=e[1], e_v=e[2], gap=gap))
        min_rv = min(r[2], min_rv)
        if e[2] < .1 and stopped is None:
            stopped = t
        if abs(e[1]-4.95) < .05 and abs(e[3]) < .05:
            arrived, arrived_x, arrived_gap = t, e[0], gap
            break
        v = speed if chosen is None else chosen.plan.speed_at(t+DT-chosen.wait)
        conn.vehicle.setSpeed("r", v)
        conn.vehicle.setSpeed("e", speed)
        if (e[0] < 1000 and abs(e[1]-8.25) < .05
                and (last_request is None or t-last_request >= 1-1e-9)
                and safety_gate(e, sense(e, states), target=4.95)):
            conn.vehicle.changeLane("e", 1, 1.)
            if request is None:
                request = t
            last_request = t
        conn.simulationStep()
        collisions += len(conn.simulation.getCollidingVehiclesIDList()) > 0
        teleports += len(conn.simulation.getStartingTeleportIDList())
        states = state(conn)
        if set(states) != set(initial):
            break
    centered_before = arrived is not None and arrived_x < 1000 and collisions == 0 and teleports == 0
    return dict(status="observed", mode=mode, initial_v=speed, distance=round(distance,4),
                horizon=round(horizon,4), count=len(ws),
                earliest_merge=round(earliest.merge_start,4) if ws else None,
                latest_wait=round(latest.wait,4) if ws else None,
                chosen_wait=round(chosen.wait,4) if chosen else None,
                chosen_brake=round(chosen.plan.brake,6) if chosen else None,
                request=request, centered=arrived, centered_x=arrived_x, centered_gap=arrived_gap,
                any_lane_merge_before_end=centered_before,
                ahead_merge_before_end=centered_before and arrived_gap>=8.-1e-6,
                attained_by_nominal_time=centered_before and arrived_gap>=8.-1e-6 and arrived<=horizon+1e-8,
                min_receiver_v=min_rv, entrant_stopped=stopped, collisions=collisions, teleports=teleports)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    net = build_network(output/"road")
    route = output/"case.rou.xml"
    traci = lock_traci()
    conn = None
    rows, trace = [], []
    options = ["-n", str(net), "-r", str(route), "--step-length", ".1", "--lanechange.duration", "1",
               "--time-to-teleport", "-1", "--collision.action", "warn", "--collision.mingap-factor", "0",
               "--seed", "271", "--no-step-log", "true", "--duration-log.disable", "true",
               "--error-log", str(output/"sumo_warnings.log")]
    try:
        for v in (8., 18., 28.8):
            for available in (1.,2.,3.,3.3,3.5,4.,5.,6.):
                initial = {"e":(2,1000-v*available,v), "r":(1,1000-v*available-3.,v)}
                for mode in ("safety_only","early","latest"):
                    write_routes(route, initial, edges="upstream downstream")
                    if conn is None:
                        traci.start([binary("sumo"), *options], label="gap_deadline")
                        conn = traci.getConnection("gap_deadline")
                        (output/"manifest.json").write_text(json.dumps(dict(version=conn.getVersion(),
                            physical=PHYSICAL, dx=3, step=DT, options=options),indent=2),encoding="utf-8")
                    else:
                        conn.load(options)
                    rows.append(dict(nominal_available=available, depart_v=v, **trial(conn,initial,mode,trace)))
    finally:
        if conn is not None:
            conn.close()
        csv_out(output/"outcomes.csv", rows)
        csv_out(output/"trajectory.csv", trace)
    print(f"{len(rows)} physical runs, {len(trace)} frames")


if __name__ == "__main__":
    main()
