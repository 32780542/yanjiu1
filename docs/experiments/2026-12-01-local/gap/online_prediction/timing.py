"""Does choosing the preparation time change what the receiver can predict?"""

import argparse
import csv
import gzip
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from local_gap import Body, plan_gap, windows


def feasible_starts(row, verify):
    def body(position, speed):
        if row[position]:
            return Body(float(row[position]), float(row[speed]))
        return None

    speed = float(row["ego_v"])
    entrant = body("initial_dx", "entrant_v")
    front = body("leader_dx", "leader_v")
    rear = body("follower_dx", "follower_v")
    starts = {
        tick for tick in range(51)
        if plan_gap(speed, entrant, front, rear, prep=tick / 10).feasible
    }
    if verify:
        all_plans = windows(speed, entrant, 6.0, front, rear)
        exhaustive = {round(10 * plan.merge_start) for plan in all_plans}
        assert starts == exhaustive, (row["seed"], row["e"], row["r"], starts ^ exhaustive)
    return starts


def summarize(data, destination, verify=False):
    counts = defaultdict(Counter)
    with gzip.open(data / "candidates.csv.gz", "rt", newline="") as source:
        for r in csv.DictReader(source):
            if r["first_eligible"] != "1":
                continue
            flexible = feasible_starts(r, verify)
            fixed = {30} & flexible
            assert bool(fixed) == bool(int(r["solver_feasible"]))
            strict = r["outcome"] == "strict"
            onset = round(10 * (float(r["motion"]) - float(r["t"]))) if r["motion"] else None
            for model, starts in (("fixed_3s", fixed), ("variable_prep", flexible)):
                for flow in (r["flow"], "all"):
                    c = counts[flow, model]
                    c["pairs"] += 1
                    c["feasible_pair_start_ticks"] += len(starts)
                    c["observed_strict"] += strict
                    c["has_plan"] += bool(starts)
                    c["has_plan_and_strict"] += bool(starts) and strict
                    c["has_plan_no_onset"] += bool(starts) and onset is None
                    c["strict_at_predicted_onset_tick"] += strict and onset in starts
                    c["strict_within_one_tick"] += strict and any(abs(t - onset) <= 1 for t in starts)
    with destination.open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, ["flow", "model", *next(iter(counts.values()))])
        writer.writeheader()
        for (flow, model), values in counts.items():
            writer.writerow(dict(flow=flow, model=model, **values))
            if flow == "all":
                print(model, dict(values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=HERE / "data/timing.csv")
    parser.add_argument("--verify", action="store_true", help="Also exhaustively enumerate waiting before braking")
    args = parser.parse_args()
    summarize(HERE / "data", args.out, args.verify)
