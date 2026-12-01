"""Compare paired arrival tapes and the same upstream six-car groups."""

import argparse
import csv
import gzip
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXED = HERE.parent / "open_flow_reception/checkpoint/cases"


def records(folder, name):
    with gzip.open(folder / name, "rt", newline="") as stream:
        return list(csv.DictReader(stream))


def measure(folder):
    case = json.loads((folder / "case.json").read_bytes())
    vehicles = records(folder, "vehicles.csv.gz")
    starts = records(folder, "receptions.csv.gz")
    cohorts = records(folder, "cohorts.csv.gz")
    groups = {frozenset(r["ids"].split()): r["neck_stable"] == r["out_stable"] == "1"
              for r in cohorts if r["kind"] == "natural_upstream"}
    entry = {r["id"]: (r["entered_s"], r["actual_lane"], r["actual_x"], r["actual_speed"])
             for r in vehicles}
    assert len(entry) == len(vehicles) == case["requested"]
    assert sum(bool(r["arrived_s"]) for r in vehicles) == case["arrived"]
    assert all(len(ids) == 6 for ids in groups)
    stage_counts = ("up_crossings", "neck_crossings", "out_crossings", "after_crossings")
    assert sum(int(r[k]) for r in vehicles for k in stage_counts) == case["all_crossings"]
    calls = json.loads((folder / "trigger_counts.json").read_bytes())["calls"]
    assert calls.get("gap_start", 0) == len(starts)
    return case, entry, groups, {
        "requested": case["requested"], "entered": case["entered"], "arrived": case["arrived"],
        "collisions": case["collision"], "teleports": case["teleports"],
        "starts": len(starts), "strict": sum(r["strict"] == "True" for r in starts),
        "already_moving": sum(r["outcome"] == "already_moving" for r in starts),
        "unknown": sum(r["outcome"].startswith("unknown") for r in starts),
        "stable_up": len(groups), "retained": sum(groups.values()), "crossings": case["all_crossings"],
    }


def report(root, out, seeds):
    rows = []
    for seed in seeds:
        for flow in (1500, 1750, 2000):
            name = f"f{flow}_s{seed}_geometry_gap"
            a, cars_a, old, fixed = measure(FIXED / name)
            b, cars_b, new, earliest = measure(root / name)
            assert a["hash"] == b["hash"] and cars_a.keys() == cars_b.keys()
            shared = old.keys() & new.keys()
            row = dict(seed=seed, flow=flow, input_sha256=a["hash"],
                       same_entry=sum(cars_a[i] == cars_b[i] for i in cars_a),
                       shared_groups=len(shared), both=sum(old[k] and new[k] for k in shared),
                       fixed_only=sum(old[k] and not new[k] for k in shared),
                       earliest_only=sum(new[k] and not old[k] for k in shared),
                       neither=sum(not old[k] and not new[k] for k in shared))
            for label, metrics in (("fixed", fixed), ("earliest", earliest)):
                row.update({f"{label}_{k}": v for k, v in metrics.items()})
            rows.append(row)
    with out.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print({k: sum(r[k] for r in rows) for k in rows[0] if k not in ("seed","flow","input_sha256")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", default=HERE / "flow_timing_results")
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--remaining", action="store_true", help="Score the independent 18 arrival tapes")
    args = parser.parse_args()
    seeds = range(120203, 120209) if args.remaining else (120201, 120202)
    default_name = "flow_validation.csv" if args.remaining else "flow_timing.csv"
    report(args.root, args.out or HERE / "data" / default_name, seeds)
