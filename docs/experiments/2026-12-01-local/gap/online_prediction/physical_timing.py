"""Paired physical execution of fixed and earliest nominal merge-time plans."""

import argparse
import csv
import gzip
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
import gap_holdout as holdout
from local_gap import plan_gap

trial = holdout.trial


def earliest_plan(speed, entrant, lead=None, rear=None):
    for tick in range(51):
        plan = plan_gap(speed, entrant, lead, rear, prep=tick / 10)
        if plan.feasible:
            return plan
    return plan


def run_case(connection, case, method, trace):
    plans = []

    def choose(*geometry, terminal_only=False):
        if terminal_only:
            return plan_gap(*geometry, terminal_only=True)
        if method == "fixed":
            p = plan_gap(*geometry)
        else:
            p = earliest_plan(*geometry)
        plans.append(p)
        return p

    # Both entrants may request for five seconds. Their safety gate retains
    # its original inputs and receives no planned time from the receiver.
    with patch.multiple(trial, plan_gap=choose, PREP=5., END=6.):
        result = trial.run_one(connection, case, "active", trace)
    holdout.score(result, trace)
    plan = plans[0] if plans else None
    result.update(mode=method, planned_onset=plan.prep if plan and plan.feasible else None,
                  strict_by_six=result["strict_merge"] and result["centered"] <= 6.,
                  disturbance=case.disturbance or "coast")
    return result


def run(folder):
    folder.mkdir(parents=True, exist_ok=False)
    route = folder / "case.rou.xml"
    options = ["-n", str(trial.VARIANT / "scenarios/formation/straight_2.net.xml"),
               "-r", str(route), "--step-length", ".1", "--lanechange.duration", "1",
               "--time-to-teleport", "-1", "--collision.action", "warn", "--collision.mingap-factor", "0",
               "--seed", "271", "--no-step-log", "true", "--duration-log.disable", "true",
               "--error-log", str(folder / "sumo.log")]
    results = []
    connection = None
    with gzip.open(folder / "samples.csv.gz", "wt", newline="") as samples:
        writer = None
        try:
            for case in holdout.cases():
                first = None
                for method in ("fixed", "earliest"):
                    trial.write_routes(route, trial.initial(case))
                    if connection is None:
                        traci = trial.lock_traci()
                        traci.start([trial.binary("sumo"), *options], label="timing")
                        connection = traci.getConnection("timing")
                    else:
                        connection.load(options)
                    trace = []
                    results.append(run_case(connection, case, method, trace))
                    if trace and first is None:
                        first = trace[0].copy()
                    elif trace:
                        assert trace[0] == first, case.name
                    for frame in trace:
                        frame["mode"] = method
                    if trace:
                        if writer is None:
                            writer = csv.DictWriter(samples, fieldnames=trace[0])
                            writer.writeheader()
                        writer.writerows(trace)
        finally:
            if connection is not None:
                connection.close()
            trial.csv_out(folder / "outcomes.csv", results)
    print(len(results), "SUMO runs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    run(parser.parse_args().folder.resolve())
