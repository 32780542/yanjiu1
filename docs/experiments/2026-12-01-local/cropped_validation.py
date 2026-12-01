"""Independent physical validation of the frozen cropped-window controller."""
import argparse
import csv
import gzip
import hashlib
import json
from itertools import product
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from prospective import HERE, SEEDS, SIZES, SPACINGS, dependency_hashes, tape_for

CROPPED = HERE / "corridor" / "cropped"
VISIBLE = CROPPED.parent / "visible_slots"


def controller_hashes(mode):
    files = [CROPPED / "crop_policy.py"]
    if mode == "visible":
        files.append(VISIBLE / "visible_policy.py")
    return {**dependency_hashes(), **{p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}


def evaluate(out, seed, size, spacing, mode):
    tape = tape_for(size, spacing, seed)
    with TemporaryDirectory(prefix="physical_", dir=out) as scratch:
        folder = Path(scratch) / "case"
        entry = Path(scratch) / "input.json"
        entry.write_text(json.dumps(tape), encoding="utf8")
        runner = ([str(VISIBLE / "run_visible.py"), str(folder)] if mode == "visible" else
                  [str(CROPPED / "run_cropped.py"), "--out", str(folder)])
        subprocess.run([sys.executable, "-B", *runner, "--input", str(entry), "--seed", str(seed)],
                       check=True, capture_output=True, timeout=300)
        result = json.loads((folder / "result.json").read_bytes())
        with gzip.open(folder / "samples.csv.gz", "rt") as source:
            first = []
            for row in csv.DictReader(source):
                if float(row["t"]) > .1:
                    break
                first.append(tuple(row[k] for k in ("id", "edge", "x", "y", "lane", "speed")))
        rec = dict(seed=seed, size=size, spacing=spacing, mode=mode, initial=len(first),
                   first_frame=hashlib.sha256(repr(sorted(first)).encode("ascii")).hexdigest(),
                   input_sha=result["input_sha256"], arrived=len(result["arrived"]),
                   collided=len(result["collisions"]), teleported=len(result["teleports"]),
                   all_moves=len(result["crossings"]))
        for stage, point in (("form", "upstream"), ("contract", "middle"), ("expand", "expanded")):
            snap = result["snapshots"].get(point, {})
            geo = snap.get("geometry", {})
            rec[stage] = snap.get("preceding_good_seconds", 0) >= 1 and geo["instant_good"]
            rec[stage + "_lanes"] = "/".join(map(str, geo.get("counts", ())))
            rec[stage + "_moves"] = result["phases"].get(stage, {}).get("actual")
        return rec


def collect(root, reference):
    matched = []
    for file in sorted(root.glob("2*_*.json")):
        pair = reference / file.name
        if not pair.is_file():
            continue
        row = json.loads(file.read_bytes())
        refs = json.loads(pair.read_bytes())
        assert all(r["first_frame"] == row["first_frame"] and r["input_sha"] == row["input_sha"]
                   for r in refs)
        matched.append(row)
    if matched:
        with (root / "matched.csv").open("w", encoding="utf8", newline="") as f:
            writer = csv.DictWriter(f, matched[0])
            writer.writeheader()
            writer.writerows(matched)
    return matched


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--through-seed", type=int, default=SEEDS.stop - 1)
    p.add_argument("--pair-with", type=Path)
    p.add_argument("--mode", choices=["cropped", "visible"], default="cropped")
    args = p.parse_args()
    args.root.mkdir(exist_ok=True, parents=True)
    if args.pair_with:
        print(len(collect(args.root, args.pair_with)), "verified first-frame pairs")
    else:
        hashes = controller_hashes(args.mode)
        stamp = args.root / "frozen.json"
        if not stamp.is_file():
            stamp.write_text(json.dumps(hashes, indent=2), encoding="utf8")
        assert json.loads(stamp.read_bytes()) == hashes
        for seed in SEEDS:
            if seed > args.through_seed:
                break
            for size, spacing in product(SIZES, SPACINGS):
                f = args.root / f"{seed}_{size}_{spacing}.json"
                if not f.exists():
                    assert hashes == controller_hashes(args.mode)
                    row = evaluate(args.root, seed, size, spacing, args.mode)
                    tmp = f.with_suffix(".partial")
                    tmp.write_text(json.dumps(row), encoding="utf8")
                    tmp.replace(f)
            print("Completed seed", seed, flush=True)
