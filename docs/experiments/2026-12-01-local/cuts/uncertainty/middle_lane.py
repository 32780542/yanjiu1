"""Exact lane-count information required by a middle-lane observer in a 3-to-2 drop."""
from collections import Counter, defaultdict
import argparse
import csv
import gzip
from itertools import groupby
import json
from pathlib import Path

from verify import HELDOUT, HERE, table_oracle


def possible(counts, target_zero):
    """First direction of a specified lane-1 member in all lexicographically best flows."""
    a, middle, _ = counts
    going_left = min(middle, max(0, target_zero - a))
    return {move for move, available in ((-1, going_left), (0, middle - going_left)) if available}


def common(seen, hidden, target_zero):
    """Actions individually compatible with some optimum in every completed census."""
    x, y, _ = seen
    return {move for move, valid in ((-1, x + hidden < target_zero),
                                     (0, x + y > target_zero)) if valid}


def verify_formulas():
    complete_checks = hidden_checks = 0
    for lanes0 in range(6):
        for lanes1 in range(1, 6):
            for lanes2 in range(6):
                seen = (lanes0, lanes1, lanes2)
                for hidden in range(7):
                    q = (sum(seen) + hidden + 1) // 2
                    accepted = {-1, 0}
                    for extra0 in range(hidden + 1):
                        for extra1 in range(hidden - extra0 + 1):
                            full = (lanes0 + extra0, lanes1 + extra1,
                                    lanes2 + hidden - extra0 - extra1)
                            actual = set(table_oracle(full, 1, (0, 1), "fixed"))
                            assert possible(full, q) == actual
                            accepted &= actual
                            complete_checks += 1
                    assert common(seen, hidden, q) == accepted
                    if (sum(seen) + hidden) % 2 == 0:
                        assert (not accepted) == (hidden >= lanes1 + abs(lanes0-lanes2))
                    hidden_checks += 1
    return complete_checks, hidden_checks


def component(rows, ego):
    ordered = sorted(rows, key=rows.get)
    pos = ordered.index(ego)
    left = right = pos
    while left and rows[ordered[left]] - rows[ordered[left-1]] <= 50:
        left -= 1
    while right+1 < len(ordered) and rows[ordered[right+1]] - rows[ordered[right]] <= 50:
        right += 1
    return ordered[left:right+1]


def evaluate():
    with gzip.open(HERE / "preview_views.csv.gz", "rt") as f:
        snapshots = list(csv.DictReader(f))
    size_counts = defaultdict(Counter)
    for row in snapshots:
        if row["stage"] != "contract" or row["ego"] != "1":
            continue
        seen = tuple(map(int, row["seen"].split("/")))
        hidden = int(row["hidden"])
        k = sum(seen) + hidden
        actions = common(seen, hidden, k // 2)
        true_actions = possible(tuple(map(int, row["full"].split("/"))), k // 2)
        assert actions <= true_actions
        size_counts[k]["middle_views"] += 1
        size_counts[k]["common_"+str(len(actions))] += 1

    folders = [HELDOUT / run for run in sorted({r["run"] for r in snapshots})]
    missing = [p for p in folders if not (p / "samples.csv.gz").is_file()]
    if missing:
        raise FileNotFoundError(f"Generate the holdout traces first; {len(missing)} missing, including {missing[0]}")
    for folder in folders:
        result = json.loads((folder / "result.json").read_bytes())
        n = len(result["entered"])
        observers = defaultdict(list)
        for vid, point in result["first_closure"].items():
            observers[point["t"]].append(vid)
        with gzip.open(folder / "samples.csv.gz", "rt") as f:
            for t, frames in groupby(csv.DictReader(f), key=lambda r: float(r["t"])):
                if t not in observers:
                    continue
                positions = {r["id"]:float(r["x"]) for r in frames}
                for vid in observers[t]:
                    x = positions[vid]
                    local = {v:p for v,p in positions.items() if x-100 <= p <= x+200}
                    group = component(local, vid)
                    global_group = component(positions, vid)
                    closed = local[group[0]]-(x-100) >= 50 and x+200-local[group[-1]] >= 50
                    known = group == global_group
                    if closed:
                        assert known
                    counts = size_counts[n]
                    counts["closure_observers"] += 1
                    counts["same_as_full_component"] += known
                    counts["closed_from_local_view"] += closed
                    counts["closed_and_whole_cohort"] += closed and len(group) == n
    rows = [dict(size=n, **{k:c[k] for k in ("middle_views","common_0","common_1","common_2",
            "closure_observers","same_as_full_component","closed_from_local_view",
            "closed_and_whole_cohort")}) for n,c in sorted(size_counts.items())]
    with (HERE / "middle_lane.csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, rows[0])
        writer.writeheader()
        writer.writerows(rows)
    return rows


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--formulas-only", action="store_true")
    args = cli.parse_args()
    print("Full-action and hidden-completion checks:", verify_formulas())
    if not args.formulas_only:
        print("Closure observations:", evaluate())
