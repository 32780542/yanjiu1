"""Unselected receiver encounters, paired active/passive, scored for the intended slot."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from random import Random
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "gap"))
import sumo_trials as trial


def cases():
    rng = Random(120128)
    for speed in (8., 18., 28.8):
        for surroundings in ("open", "leader", "follower", "both"):
            for shift in ("", "accelerate", "brake"):
                for i in range(8):
                    dx = round(rng.uniform(-2., 13.), 3)
                    dv = round(rng.uniform(-2.5, 2.5), 3)
                    leader = round(rng.uniform(13., 34.), 3) if surroundings in ("leader","both") else None
                    follower = -round(rng.uniform(12., 35.), 3) if surroundings in ("follower","both") else None
                    yield trial.Case(f"{speed:g}_{surroundings}_{shift or 'coast'}_{i}", speed, dx, dv,
                                     leader, round(rng.uniform(-1.5, 1.5), 3),
                                     follower, round(rng.uniform(-1.5, 1.5), 3), shift)


def score(row, trace):
    row["intended"] = row["strict_merge"] = False
    if row["status"] != "observed" or row["centered"] is None:
        return
    center = next(r for r in trace if r["t"] == row["centered"])
    row["intended"] = (center["rear_dx"] > 0 and (center["front_dx"] is None or center["front_dx"] > 0)
                       and row["collisions"] == row["teleports"] == 0)
    row["strict_merge"] = row["intended"] and row["min_measured_moving_slot"] >= 8 - 1e-6


def main(folder):
    folder.mkdir(parents=True, exist_ok=False)
    route = folder / "case.rou.xml"
    net = trial.VARIANT / "scenarios/formation/straight_2.net.xml"
    options = ["-n", str(net), "-r", str(route), "--step-length", ".1", "--lanechange.duration", "1",
               "--time-to-teleport", "-1", "--collision.action", "warn", "--collision.mingap-factor", "0",
               "--seed", "271", "--no-step-log", "true", "--duration-log.disable", "true",
               "--error-log", str(folder/"sumo_warnings.log")]
    connection = None
    tape = list(cases())
    (folder / "inputs.json").write_text(json.dumps([asdict(c) for c in tape]), encoding="utf8")
    results = []
    try:
        for case in tape:
            for mode in ("safety_only", "active"):
                trial.write_routes(route, trial.initial(case))
                if connection is None:
                    traci = trial.lock_traci()
                    traci.start([trial.binary("sumo"), *options], label="gap_holdout")
                    connection = traci.getConnection("gap_holdout")
                else:
                    connection.load(options)
                trace = []
                row = trial.run_one(connection, case, mode, trace)
                score(row, trace)
                row["disturbance"] = case.disturbance or "coast"
                results.append(row)
    finally:
        if connection is not None:
            connection.close()
        trial.csv_out(folder/"outcomes.csv", results)
    print(len(tape), "matched inputs;", len(results), "runs")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    main(p.parse_args().folder.resolve())
