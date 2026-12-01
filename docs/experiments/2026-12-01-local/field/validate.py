"""Check rear clearance predictions against observed, uninterrupted US-101 pair tracks."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import gzip
from math import ceil
from pathlib import Path
from statistics import mean, median

from fetch import FIRST_MS, STARTS, WINDOW_S

FOOT = 0.3048
STEP = 100
THRESHOLD = 8.0
HORIZONS = (1, 2, 3)


@dataclass(frozen=True, slots=True)
class Car:
    lane: int
    center: float
    passenger: bool


def load_window(folder):
    frames = defaultdict(dict)
    drops = set()
    raw = duplicate = 0
    for file in sorted(folder.glob("*.csv.gz")):
        with gzip.open(file, "rt", encoding="utf8") as source:
            for r in csv.DictReader(source):
                t, i = int(r["global_time"]), int(r["vehicle_id"])
                car = Car(int(r["lane_id"]), (float(r["local_y"]) - float(r["v_length"]) / 2) * FOOT,
                          r["v_class"] == "2")
                raw += 1
                if i in frames[t]:
                    duplicate += 1
                    if car != frames[t][i]:
                        drops.add((t, i))
                else:
                    frames[t][i] = car
    for t, i in drops:
        del frames[t][i]
    return frames, dict(raw=raw, duplicate=duplicate, inconsistent=len(drops),
                        frames=len(frames), retained=sum(map(len, frames.values())))


def observed_pairs(current):
    ordered = defaultdict(list)
    for i, car in current.items():
        if 1 <= car.lane <= 5:
            ordered[car.lane].append((car.center, i))
    for lane in ordered:
        ordered[lane].sort()
    for lane, vehicles in ordered.items():
        for j, (s, receiver) in enumerate(vehicles):
            if not current[receiver].passenger:
                continue
            same_lead = vehicles[j + 1][0] if j + 1 < len(vehicles) else float("inf")
            for adjacent in (lane - 1, lane + 1):
                side = ordered.get(adjacent, ())
                rank = bisect_right(side, (s, float("inf")))
                if rank == len(side):
                    continue
                ahead, entrant = side[rank]
                if ahead <= same_lead and ahead - s <= 60 and current[entrant].passenger:
                    yield receiver, entrant


def observations(frames, start, stats):
    rows = []
    for t in range(start + 5000, start + (WINDOW_S - 4) * 1000, 5000):
        current, before = frames.get(t, {}), frames.get(t - 1000, {})
        for receiver, entrant in observed_pairs(current):
            stats["pair_snapshots"] += 1
            if receiver not in before or entrant not in before:
                stats["missing_past"] += 1
                continue
            r, e = current[receiver], current[entrant]
            d = e.center - r.center
            dv = d - (before[entrant].center - before[receiver].center)
            forecast_path = []
            for dt in range(STEP, 3501, STEP):
                state = frames.get(t + dt, {})
                if receiver not in state or entrant not in state:
                    break
                forecast_path.append((state[entrant].center - state[receiver].center,
                                      state[entrant].lane, state[receiver].lane))
            for h in HORIZONS:
                left, right = h * 10 - 5, h * 10 + 5
                if len(forecast_path) < right:
                    stats[f"lost_h{h}"] += 1
                    continue
                sample = forecast_path[left - 1:right]
                true_gap = min(q[0] for q in sample)
                pred_gap = min(d + dv * (h - .5), d + dv * (h + .5))
                # Later observed occupancy is used only to describe outcome subgroups.
                merged = (all(q[2] == r.lane for q in forecast_path[:right])
                          and all(q[1] == r.lane for q in forecast_path[right - 3:right]))
                rows.append(dict(h=h, static=d, cv=pred_gap, measured=true_gap,
                                 observed_entry=merged, t=t, receiver=receiver, entrant=entrant))
    return rows


def summarize(rows, bands, split):
    records = []
    for h in HORIZONS:
        for name, by in (("all", lambda r: True), ("observed_entry", lambda r: r["observed_entry"])):
            selected = [r for r in rows if r["h"] == h and by(r)]
            if not selected:
                continue
            for model, half_width in (("static", 0.), ("cv", 0.), ("cv_band", bands[h])):
                counts = Counter()
                errors = []
                for r in selected:
                    gap = r["static" if model == "static" else "cv"]
                    truth = r["measured"] >= THRESHOLD
                    if gap - half_width >= THRESHOLD:
                        counts["tp" if truth else "fp"] += 1
                    elif gap + half_width < THRESHOLD:
                        counts["fn" if truth else "tn"] += 1
                    else:
                        counts["ambiguous"] += 1
                    errors.append(abs(gap - r["measured"]))
                records.append(dict(window=split, subset=name, horizon_s=h, model=model,
                                    pair_snapshots=len(selected), unique_pairs=len({
                                        (r["receiver"], r["entrant"]) for r in selected}),
                                    sufficient=sum(r["measured"] >= THRESHOLD for r in selected),
                                    **{k: counts[k] for k in ("tp","fp","tn","fn","ambiguous")},
                                    error_mean_m=round(mean(errors), 3), error_median_m=round(median(errors), 3),
                                    band_m=round(half_width, 3)))
    return records


def main(data, report):
    evaluations, quality = [], []
    for number, start in enumerate(STARTS):
        frames, stats = load_window(data / str(start))
        if stats["frames"] != WINDOW_S * 10:
            raise ValueError(f"Window {start} has {stats['frames']} of {WINDOW_S * 10} expected frames")
        stats = Counter(stats)
        rows = observations(frames, FIRST_MS + start * 1000, stats)
        quality.append(dict(start_s=start, **stats))
        if number == 0:
            bands = {}
            for h in HORIZONS:
                errs = sorted(abs(r["cv"] - r["measured"]) for r in rows if r["h"] == h)
                bands[h] = errs[ceil(.95 * len(errs)) - 1]
        evaluations.extend(summarize(rows, bands, start))
    for name, records in (("prediction.csv", evaluations), ("quality.csv", quality)):
        fields = dict.fromkeys(k for r in records for k in r)
        with (report / name).open("w", newline="", encoding="utf8") as out:
            writer = csv.DictWriter(out, fields)
            writer.writeheader()
            writer.writerows(records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    main(args.cache, args.out)
