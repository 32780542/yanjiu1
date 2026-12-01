"""Find when observed physical crossings first made excess lane-count cost irreversible."""
from collections import Counter, defaultdict
import csv
import gzip
from itertools import accumulate, groupby
import json
from pathlib import Path
from statistics import median
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent


def cut_flows(current, target):
    assert sum(current) == sum(target)
    return list(accumulate(a-b for a, b in zip(current, target)))[:-1]


def audit(case, stage):
    m = case["metrics"]
    start, end = ("upstream", "middle") if stage == "contract" else ("middle", "expanded")
    t0, t1 = case["ticks"][start], case["ticks"][end]
    k = m["size"]
    goal = (k//2, k//2, 0) if stage == "contract" else (k//3,) * 3
    prior = "form" if stage == "contract" else "contract"
    current = tuple(map(int, m[prior+"_lanes"].split("/")))
    flow = cut_flows(current, goal)
    lower = sum(map(abs, flow))
    assert lower == m[stage+"_min"]
    ever_even = not any(flow)
    moves = opposing = after = 0
    excess_on_boundary = [0, 0]
    first = None
    for tick, events in groupby((e for e in case["events"] if t0 < e[0] <= t1), key=lambda e: e[0]):
        positive, negative = Counter(), Counter()
        for _, _, src, dest in events:
            assert abs(src-dest) == 1
            (positive if dest > src else negative)[min(src, dest)] += 1
            moves += 1
        for j, before in enumerate(flow):
            p, n = positive[j], negative[j]
            flow[j] = before-p+n
            delta = p+n+abs(flow[j])-abs(before)
            assert delta == 2*max(p-max(before,0), n-max(-before,0))
            excess_on_boundary[j] += delta
            opposing += 2*min(p, n)
            if ever_even:
                after += delta
            if delta and first is None:
                first = round((tick-t0)*.1, 1)
        ever_even |= not any(flow)
    final = tuple(map(int, m[stage+"_lanes"].split("/")))
    assert flow == cut_flows(final, goal) and moves == m[stage+"_moves"]
    missing = sum(map(abs, flow))
    excess = sum(excess_on_boundary)
    assert excess == moves + missing - lower and excess % 2 == 0
    return dict(seed=m["seed"], size=k, spacing=m["spacing"], mode=m["mode"], stage=stage,
                stable=m[stage], balanced=not any(flow), minimum=lower, crossings=moves,
                outstanding=missing, excess=excess, at_boundary_01=excess_on_boundary[0],
                at_boundary_12=excess_on_boundary[1], same_tick_opposed=opposing,
                after_first_balanced=after, first_excess_s=first)


def save(path, rows, compressed=False):
    opener = gzip.open if compressed else open
    with opener(path, "wt", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, rows[0])
        w.writeheader()
        w.writerows(rows)


def main():
    groups = defaultdict(list)
    with ZipFile(HERE.parent/"study"/"burden_validation"/"records.zip") as z:
        for name in sorted(z.namelist()):
            data = json.loads(z.read(name))
            for stage in ("contract","expand"):
                r = audit(data, stage)
                groups[r["size"],r["mode"],stage].append(r)
    rows = [r for group in groups.values() for r in group]
    assert len(rows) == 2560
    save(HERE/"crossing_regret_cases.csv.gz", rows, True)
    summary = []
    for (size, mode, stage), group in sorted(groups.items()):
        times = [r["first_excess_s"] for r in group if r["first_excess_s"] is not None]
        rec = dict(size=size, mode=mode, stage=stage, trials=len(group),
                   stable=sum(r["stable"] for r in group), ever_excess=len(times),
                   median_first_excess_s=median(times) if times else None)
        for field in ("crossings", "minimum", "outstanding", "excess", "at_boundary_01",
                      "at_boundary_12", "same_tick_opposed", "after_first_balanced"):
            rec[field] = sum(r[field] for r in group)
        summary.append(rec)
    save(HERE/"crossing_regret_summary.csv", summary)
    print(len(rows), "individual stages verified;", len(summary), "size/method/stage groups")


if __name__ == "__main__":
    main()
