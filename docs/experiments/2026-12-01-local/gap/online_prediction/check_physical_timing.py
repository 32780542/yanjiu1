"""Check six-second paired outcomes from SUMO coordinates and the original tape."""

from collections import Counter, defaultdict
import csv
import gzip
from itertools import groupby
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
from gap_holdout import cases


def audit(folder):
    with (folder / "outcomes.csv").open(newline="") as stream:
        results = {(r["case"], r["mode"]): r for r in csv.DictReader(stream)}
    observed, first = {}, {}
    frames = 0
    with gzip.open(folder / "samples.csv.gz", "rt", newline="") as stream:
        for key, group in groupby(csv.DictReader(stream), lambda r: (r["case"], r["mode"])):
            trace = list(group)
            assert key not in observed
            assert [float(r["t"]) for r in trace] == [i / 10 for i in range(81)]
            frames += len(trace)
            initial = {k: v for k, v in trace[0].items() if k != "mode"}
            assert first.setdefault(key[0], initial) == initial
            start = next((i for i,r in enumerate(trace) if abs(float(r["entrant_y"]) - 4.95) > .01), None)
            center = next((i for i,r in enumerate(trace) if abs(float(r["entrant_y"]) - 1.65) < .05
                           and abs(float(r["entrant_vy"])) < .05), None)
            result = results[key]
            assert result["status"] == "observed"
            assert int(result["collisions"]) == int(result["teleports"]) == 0
            safe = start is not None and center is not None and center <= 60
            if safe:
                for r in trace[start:center + 1]:
                    rear_gap = float(r["entrant_x"]) - float(r["receiver_x"])
                    safe = safe and rear_gap >= 8 - 1e-6
                    safe = safe and (not r["front_dx"] or float(r["front_dx"]) >= 8 - 1e-6)
            observed[key] = bool(safe)
            assert observed[key] == (result["strict_by_six"] == "True")
    matched = defaultdict(Counter)
    inputs = list(cases())
    assert len(results) == len(observed) == 2 * len(inputs)
    for c in inputs:
        pair = observed[c.name, "fixed"], observed[c.name, "earliest"]
        matched[c.disturbance or "coast"][pair] += 1
        matched["all"][pair] += 1
    print(frames, "physical samples,", len(inputs), "pairs", dict(matched))


if __name__ == "__main__":
    audit(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "physical_timing_results")
