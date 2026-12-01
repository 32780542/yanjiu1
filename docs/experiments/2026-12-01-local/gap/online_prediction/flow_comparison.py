"""Compare six matched arrival tapes and the same upstream six-car groups."""

import csv
import gzip
import json
from pathlib import Path
import sys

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
    return case, entry, groups, {
        "requested": case["requested"], "entered": case["entered"], "arrived": case["arrived"],
        "collisions": case["collision"], "teleports": case["teleports"],
        "starts": len(starts), "strict": sum(r["strict"] == "True" for r in starts),
        "already_moving": sum(r["outcome"] == "already_moving" for r in starts),
        "unknown": sum(r["outcome"].startswith("unknown") for r in starts),
        "stable_up": len(groups), "retained": sum(groups.values()), "crossings": case["all_crossings"],
    }


def report(root, out):
    rows = []
    for seed in (120201, 120202):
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
    data = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "flow_timing_results"
    report(data, Path(sys.argv[2]) if len(sys.argv)>2 else HERE / "data/flow_timing.csv")
