"""Verify and package the first prespecified seed's complete physical traces."""
import argparse
import hashlib
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from audit_holdout import audit
from prospective import MODES, SEEDS, SIZES, SPACINGS

FILES = ("samples.csv.gz", "result.json", "input.json", "sumo.log")


def archive(root, out):
    seed = SEEDS.start
    rows = []
    with ZipFile(out, "w", ZIP_DEFLATED) as target:
        for n, d, mode in product(SIZES, SPACINGS, MODES):
            expected = json.loads((root / f"{seed}_{n}_{d}.json").read_bytes())
            row = next(r for r in expected if r["mode"] == mode)
            with ZipFile(root / f"sample_{n}_{d}_{mode}.zip") as src, TemporaryDirectory() as scratch:
                folder = Path(scratch)
                for name in FILES:
                    (folder / name).write_bytes(src.read(name))
                first, frames, events = audit(folder)
                stamp = hashlib.sha256(repr(list(first)).encode("ascii")).hexdigest()
                assert stamp == row["first_frame"] and events == row["all_moves"]
                assert hashlib.sha256((folder / "input.json").read_bytes()).hexdigest() == row["input_sha"]
                for name in FILES:
                    target.write(folder / name, f"n{n}_d{d}_{mode}/{name}")
                rows.append(dict(size=n, spacing=d, mode=mode, frames=frames, crossings=events))
        manifest = dict(seed=seed, runs=len(rows), frames=sum(r["frames"] for r in rows),
                        crossings=sum(r["crossings"] for r in rows), cases=rows)
        target.writestr("audit.json", json.dumps(manifest, indent=2))
    print({k: v for k, v in manifest.items() if k != "cases"})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    archive(args.root, args.output)
