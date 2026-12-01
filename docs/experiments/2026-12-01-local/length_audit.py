"""Paired change of physical road length on the frozen 18/24-car trials."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
import importlib.util
from itertools import groupby, product
import json
from pathlib import Path
import subprocess
import sys

from holdout import HERE, MODES, initial

PROFILES = {
    "base": (1450, 800, 1000),
    "long_up": (2850, 800, 1000),
    "long_mid": (1450, 2400, 1000),
    "long_out": (1450, 800, 2400),
    "long_all": (2850, 2400, 2400),
}


def load_runner():
    folder = HERE / "corridor"
    sys.path.insert(0, str(folder))
    spec = importlib.util.spec_from_file_location("physical_corridor", folder / "run.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    return runner


def compute(size, spacing, seed, mode, profile, folder):
    runner = load_runner()
    import road
    up, mid, out = PROFILES[profile]
    road.EDGES = runner.EDGES = (("up", 0, up, 3), ("neck", up, up+mid, 2),
                                 ("out", up+mid, up+mid+out, 3))
    runner.demand = lambda case, chosen_seed: initial(size, spacing, chosen_seed)
    runner.run(mode, "holdout", seed, folder, max_time=round((up+mid+out)/15)+50)


def audit(size, spacing, seed, mode, profile, folder):
    up, mid, out = PROFILES[profile]
    bounds = {"up": up-200, "neck": up+mid-200, "out": up+mid+out}
    with gzip.open(folder / "samples.csv.gz", "rt") as f:
        stats = {edge:Counter() for edge in bounds}
        best_fit = {edge:float("inf") for edge in bounds}
        for _, block in groupby(csv.DictReader(f), key=lambda r:r["t"]):
            rows = list(block)
            edge = rows[0]["edge"]
            if len(rows) != size or any(r["edge"] != edge for r in rows):
                for s in stats.values():
                    s["streak"] = 0
                continue
            x = [float(r["x"]) for r in rows]
            if max(x) >= bounds[edge]:
                continue
            s = stats[edge]
            s["frames"] += 1
            lanes = 2 if edge == "neck" else 3
            groups = [[] for _ in range(lanes)]
            speeds = [float(r["speed"]) for r in rows]
            body_error = 0.
            for r, xi in zip(rows, x):
                lane = int(r["lane"])
                groups[lane].append(xi)
                body_error = max(body_error, abs(float(r["y"]) - (lane+.5)*3.3))
            if any(len(col) != size//lanes for col in groups):
                s["streak"] = 0
                continue
            s["balanced"] += 1
            d = 5.5 + .85 * sum(speeds) / size
            def fit(phase):
                origins = [xi + d*(i+.5*((lane+phase)%2)) for lane,col in enumerate(groups)
                           for i,xi in enumerate(sorted(col, reverse=True))]
                mean = sum(origins)/len(origins)
                return max(abs(v-mean) for v in origins)
            error = min(fit(k) for k in range(2 if lanes == 2 else 1))
            best_fit[edge] = min(best_fit[edge],error)
            good = error <= 2 and body_error <= .1 and max(speeds)-min(speeds) <= 1
            s["streak"] = s["streak"]+1 if good else 0
            s["best"] = max(s["best"],s["streak"])
    raw = json.loads((folder / "result.json").read_bytes())
    rec = dict(size=size, spacing_m=spacing, seed=seed, mode=mode, profile=profile,
               hash=raw["input_sha256"], entered=len(raw["entered"]), arrived=len(raw["arrived"]),
               collisions=len(raw["collisions"]),teleports=len(raw["teleports"]))
    for edge,s in stats.items():
        rec[f"{edge}_available_s"] = round(.1*max(0,s["frames"]-1),1)
        rec[f"{edge}_balanced_frames"] = s["balanced"]
        rec[f"{edge}_best_fit_m"] = round(best_fit[edge],3) if s["balanced"] else None
        rec[f"{edge}_hold_s"] = round(.1*max(0,s["best"]-1),1)
    return rec


def one(args):
    root, base, size, spacing, seed, mode, profile = args
    name = f"n{size}_d{spacing}_s{seed}_{mode}"
    folder = base/name if profile == "base" else root/profile/name
    if profile != "base" and not (folder/"result.json").exists():
        proc = subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()),str(root),str(base),
                               "--one", str(size),str(spacing),str(seed),mode,profile],
                              capture_output=True,errors="replace",timeout=900)
        if proc.returncode:
            raise RuntimeError(str(folder)+"\n"+proc.stderr[-1800:])
    return audit(size,spacing,seed,mode,profile,folder)


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("holdout",type=Path)
    p.add_argument("--one",nargs=5)
    args=p.parse_args()
    if args.one:
        n,d,seed,mode,profile=args.one
        compute(int(n),int(d),int(seed),mode,profile,args.root/profile/f"n{n}_d{d}_s{seed}_{mode}")
    else:
        jobs = [(args.root,args.holdout,*params) for params in product(
            (18,24),(24,40),(120101,120104,120107),MODES,PROFILES)]
        with ThreadPoolExecutor(3) as pool:
            rows=list(pool.map(one,jobs))
        for i in range(0,len(rows),len(PROFILES)*len(MODES)):
            assert len({r["hash"] for r in rows[i:i+len(PROFILES)*len(MODES)]}) == 1
        with (args.root/"lengths.csv").open("w",newline="",encoding="utf8") as f:
            w=csv.DictWriter(f,rows[0])
            w.writeheader()
            w.writerows(rows)
        print(len(rows),"matched length cases")
