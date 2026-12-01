"""Prospective physical corridor tests with the frozen 11.24-derived policies."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import importlib.util
from itertools import product
import json
from pathlib import Path
from random import Random
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SIZES = (6, 12, 18, 24)
SPACINGS = (24, 40)
SEEDS = tuple(range(120101, 120109))
MODES = ("baseline", "geometry", "geometry_gap")


def initial(size, spacing, seed):
    rng = Random(seed)
    rows = []
    # Begin with equal lane populations but imperfect offsets, headways and speeds.
    # All three methods receive this identical physical tape.
    for layer in range(size // 3):
        for lane in range(3):
            x = 425 - layer * spacing - (spacing / 2 if lane == 1 else 0) + rng.uniform(-4, 4)
            rows.append(dict(vehicle_id=f"v{len(rows)}", lane=lane, x=round(x, 4),
                             requested_s=0., speed=round(rng.uniform(26.8, 29.4), 4)))
    return sorted(rows, key=lambda row: -row["x"])


def dependency_hashes(modes=MODES):
    files = ("corridor/run.py", "corridor/road.py", "corridor/policy.py", "corridor/measure.py",
             "gap/local_gap.py", "cuts/lane_assignment.py")
    if "preview" in modes:
        files += ("cuts/history/history_policy.py", "cuts/history/preview.py")
    return {f: hashlib.sha256((HERE / f).read_bytes()).hexdigest() for f in files}


def worker(size, spacing, seed, mode, folder):
    corridor = HERE / "corridor"
    sys.path.insert(0, str(corridor))
    spec = importlib.util.spec_from_file_location("december_corridor", corridor / "run.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    tape = initial(size, spacing, seed)
    runner.demand = lambda case, seed: tape
    runner.run(mode, "holdout", seed, folder)


def simulate(job):
    size, spacing, seed, mode, root = job
    folder = root / f"n{size}_d{spacing}_s{seed}_{mode}"
    if not (folder / "result.json").exists():
        proc = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), str(root),
                               "--one", str(size), str(spacing), str(seed), mode],
                              capture_output=True, text=True, errors="replace", timeout=300)
        if proc.returncode:
            raise RuntimeError(str(folder) + "\n" + proc.stderr[-2000:])
    result = json.loads((folder / "result.json").read_bytes())
    stages = result["phases"]
    info = dict(size=size, spacing_m=spacing, seed=seed, mode=mode,
                input_sha256=result["input_sha256"], entered=len(result["entered"]),
                arrived=len(result["arrived"]), first_tick=len(set(result["entered"].values())) == 1
                and next(iter(result["entered"].values()), None) == .1,
                collisions=len(result["collisions"]), teleports=len(result["teleports"]))
    for stage in ("form", "contract", "expand"):
        snapshot = {"form":"upstream", "contract":"middle", "expand":"expanded"}[stage]
        g = result["snapshots"].get(snapshot, {})
        p = stages.get(stage, {})
        stable = g.get("preceding_good_seconds", 0) >= 1 and g["geometry"]["instant_good"]
        info.update({stage+"_stable": stable, stage+"_ever": stage in result["first_1s_shape"],
                     stage+"_occupancy": g.get("geometry", {}).get("counts") == (
                         g["geometry"]["target"] if g else []),
                     stage+"_moves": p.get("actual"), stage+"_minimum": p.get("required_min"),
                     stage+"_max": p.get("actual_max"), stage+"_minmax": p.get("required_min_max"),
                     stage+"_repeat": p.get("actual_repeaters")})
    return info


def suite(root, workers, groups, modes):
    root.mkdir(parents=True, exist_ok=True)
    manifest = root / "frozen.json"
    fingerprints = dependency_hashes(modes)
    if manifest.exists():
        assert fingerprints == json.loads(manifest.read_bytes()), "Controller source changed"
    else:
        manifest.write_text(json.dumps(fingerprints, indent=2), encoding="utf8")
    jobs = [(*params, root) for params in product(SIZES, SPACINGS, SEEDS[:groups], modes)]
    with ThreadPoolExecutor(workers) as pool:
        data = list(pool.map(simulate, jobs))
    assert fingerprints == dependency_hashes(modes), "Controller source changed during validation"
    for i in range(0, len(data), len(modes)):
        assert len({r["input_sha256"] for r in data[i:i+len(modes)]}) == 1
    with (root / "cases.csv").open("w", newline="", encoding="utf8") as f:
        w = csv.DictWriter(f, data[0])
        w.writeheader()
        w.writerows(data)
    print(f"{len(data)} cases, {len(data)//len(modes)} fixed inputs")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--groups", type=int, choices=range(1, 9), default=8)
    p.add_argument("--preview-only", action="store_true")
    p.add_argument("--one", nargs=4)
    args = p.parse_args()
    if args.one:
        n, d, seed, mode = args.one
        worker(int(n), int(d), int(seed), mode, args.root / f"n{n}_d{d}_s{seed}_{mode}")
    else:
        suite(args.root, args.workers, args.groups, ("preview",) if args.preview_only else MODES)
