"""Independent reconstruction of every frozen trial from physical-coordinate samples."""
import argparse
from collections import Counter
import csv
import gzip
from itertools import groupby
import json
from math import floor
from pathlib import Path


def physical(y, old, index):
    lane = y / 3.3
    if abs(lane - round(lane)) <= 1e-6:
        return old if old is not None else index
    return floor(lane)


def audit(folder):
    out = json.loads((folder / "result.json").read_bytes())
    xevents, previous = [], {}
    initial = None
    total = max_error = 0
    with gzip.open(folder/"samples.csv.gz", "rt") as f:
        for timestamp, block in groupby(csv.DictReader(f), key=lambda r:r["t"]):
            rows = list(block)
            if initial is None:
                initial = tuple(sorted(tuple(r[f] for f in ("id","edge","x","y","lane","speed")) for r in rows))
            for r in rows:
                i, y = r["id"], float(r["y"])
                current = physical(y, previous.get(i), int(r["lane"]))
                if i in previous and previous[i] != current:
                    xevents.append((float(timestamp), i, previous[i], current))
                previous[i] = current
                total += 1
    stored = [(float(e["t"]),e["id"],e["old"],e["new"]) for e in out["crossings"]]
    assert sorted(stored)==sorted(xevents), folder
    points = ("initial","upstream","middle","expanded")
    for a,b,stage in zip(points,points[1:],("form","contract","expand")):
        snaps = out["snapshots"]
        if a not in snaps or b not in snaps:
            continue
        start, end = snaps[a],snaps[b]
        counts = Counter()
        for t, i, old, new in xevents:
            if start["t"] < t <= end["t"]:
                counts[i] += abs(new-old)
        stats = out["phases"][stage]
        assert all(counts[i] == n for i,n in stats["by_car"].items())
        at_start = [car["lane"] for car in start["cars"].values()]
        target = end["geometry"]["target"]
        goals = [l for l,n in enumerate(target) for _ in range(n)]
        distance = [abs(a-b) for a,b in zip(sorted(at_start),goals,strict=True)]
        assert (sum(distance),max(distance))==(stats["required_min"],stats["required_min_max"])
    return initial,total,len(xevents)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    args=p.parse_args()
    inputs, frames, events = {}, 0, 0
    for folder in sorted(q for q in args.root.iterdir() if q.is_dir()):
        key = tuple(folder.name.split("_")[:3])
        state,n,m = audit(folder)
        assert state == inputs.setdefault(key,state)
        frames += n
        events += m
    print(len(inputs),"identical initial cohorts;",frames,"vehicle-frames;",events,"physical lane changes")
