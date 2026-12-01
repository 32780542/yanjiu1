"""Prespecified, bounded matched cohort experiment with randomized initial lane counts."""
import argparse
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import importlib.util
from itertools import product
import json
from math import ceil
from pathlib import Path
from random import Random
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from holdout import HERE, dependency_hashes

MODES = ("baseline", "geometry", "preview")
SIZES = (6, 12, 18, 24)
SPACINGS = (24, 40)
SEEDS = range(220101, 220197)


def tape_for(n, d, seed):
    """Sample occupied sites without replacement. Do not favor successful formations."""
    rng = Random(seed * 10000 + n * 100 + d)
    sites = [(lane, layer) for layer in range(ceil(n/2)) for lane in range(3)]
    tape = []
    for i,(lane,layer) in enumerate(rng.sample(sites,n)):
        x = 600 - d*layer - (d/2 if lane == 1 else 0) + rng.uniform(-3,3)
        tape.append(dict(vehicle_id=f"p{i}", lane=lane, x=round(x,4), requested_s=0.,
                         speed=round(rng.uniform(27,29),4)))
    return sorted(tape, key=lambda r:-r["x"])


def run_triple(root, n, d, seed):
    corridor = HERE / "corridor"
    sys.path.insert(0, str(corridor))
    spec = importlib.util.spec_from_file_location("test_corridor",corridor/"run.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    tape = tape_for(n,d,seed)
    runner.demand = lambda case,chosen_seed:tape
    output = root / f"{seed}_{n}_{d}.json"
    records = []
    for mode in MODES:
        with TemporaryDirectory(prefix="physical_", dir=root) as scratch:
            folder = Path(scratch) / "run"
            result = runner.run(mode,"unbalanced",seed,folder)
            with gzip.open(folder/"samples.csv.gz","rt") as source:
                first = []
                for row in csv.DictReader(source):
                    if float(row["t"]) > .1:
                        break
                    first.append(tuple(row[k] for k in ("id","edge","x","y","lane","speed")))
            fingerprint = hashlib.sha256(repr(sorted(first)).encode("ascii")).hexdigest()
            rec = dict(seed=seed, size=n, spacing=d, mode=mode, initial=len(first),
                       first_frame=fingerprint, input_sha=result["input_sha256"],
                       initial_lanes="/".join(str(sum(r["lane"]==j for r in tape)) for j in range(3)),
                       arrived=len(result["arrived"]), collided=len(result["collisions"]),
                       teleported=len(result["teleports"]), all_moves=len(result["crossings"]))
            for stage,snap in (("form","upstream"),("contract","middle"),("expand","expanded")):
                check = result["snapshots"].get(snap,{})
                rec[stage] = check.get("preceding_good_seconds",0) >= 1 and check["geometry"]["instant_good"]
                rec[stage+"_ever"] = stage in result["first_1s_shape"]
                step = result["phases"].get(stage,{})
                rec[stage+"_moves"] = step.get("actual")
                rec[stage+"_min"] = step.get("required_min")
                rec[stage+"_max"] = step.get("actual_max")
                rec[stage+"_repeated"] = step.get("actual_repeaters")
            records.append(rec)
            if seed == SEEDS.start:
                archive = root / f"sample_{n}_{d}_{mode}.zip"
                with ZipFile(archive,"w",ZIP_DEFLATED) as out:
                    for name in ("samples.csv.gz","result.json","input.json","sumo.log"):
                        out.write(folder/name,name)
    assert len({r["input_sha"] for r in records}) == 1
    assert len({r["first_frame"] for r in records}) == 1
    partial = output.with_suffix(".partial")
    partial.write_text(json.dumps(records),encoding="utf8")
    partial.replace(output)


def collect(root):
    rows = []
    for path in sorted(root.glob("2*_*.json")):
        entries = json.loads(path.read_bytes())
        assert len(entries) == len(MODES) and {r["mode"] for r in entries} == set(MODES)
        rows.extend(entries)
    if rows:
        with (root/"results.csv").open("w",newline="",encoding="utf8") as f:
            w=csv.DictWriter(f,rows[0])
            w.writeheader()
            w.writerows(rows)
    return rows


def suite(root, cutoff, through):
    root.mkdir(parents=True, exist_ok=True)
    stamp = root/"frozen.json"
    fingerprints = dependency_hashes(MODES)
    if stamp.is_file():
        assert json.loads(stamp.read_bytes()) == fingerprints
    else:
        stamp.write_text(json.dumps(fingerprints,indent=2),encoding="utf8")
    for seed in SEEDS:
        if seed > through:
            break
        # A fixed order independent of previous outcomes. One simulation at a time.
        for n,d in product(SIZES,SPACINGS):
            if cutoff and datetime.now(timezone.utc) >= cutoff:
                print("Prespecified time cutoff reached")
                collect(root)
                return
            if (root/f"{seed}_{n}_{d}.json").exists():
                continue
            if dependency_hashes(MODES) != fingerprints:
                raise RuntimeError("Research controller changed during frozen validation")
            subprocess.run([sys.executable,"-B",str(Path(__file__).resolve()), str(root),
                            "--one",str(n),str(d),str(seed)],check=True,timeout=360)
        print("Completed paired seed",seed,flush=True)
    rows=collect(root)
    print(len(rows),"physical evaluations",flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--one",nargs=3,type=int)
    parser.add_argument("--until-utc",type=datetime.fromisoformat)
    parser.add_argument("--collect",action="store_true")
    parser.add_argument("--through-seed",type=int,default=SEEDS.stop-1)
    args=parser.parse_args()
    if args.one:
        run_triple(args.root.resolve(),*args.one)
    elif args.collect:
        collect(args.root)
    else:
        suite(args.root.resolve(),args.until_utc,args.through_seed)
