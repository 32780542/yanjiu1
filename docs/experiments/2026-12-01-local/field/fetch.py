"""Download three prespecified US-101 windows and preserve the original portal rows."""
import argparse
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import time
from urllib.parse import urlencode
from urllib.request import getproxies


API = "https://data.transportation.gov/resource/8ect-6jqj.csv"
FIRST_MS = 1118846979700
COLUMNS = "global_time,vehicle_id,lane_id,local_y,v_length,v_vel,v_class".split(",")
STARTS = (60, 960, 1860)
WINDOW_S = 300
CHUNK_S = 20


def fetch_chunk(start_ms, end_ms, dest):
    params = {
        "$where": f"location='us-101' and global_time >= {start_ms} and global_time < {end_ms}",
        "$select": ",".join(COLUMNS),
        "$order": "global_time,vehicle_id",
        "$limit": 200000,
    }
    curl = shutil.which("curl.exe") or shutil.which("curl")
    args = [curl, "--fail", "--silent", "--show-error", "--location", "--max-time", "90",
            "--retry", "2", "--retry-delay", "2"]
    proxy = getproxies().get("https")
    if proxy:
        args.extend(["--proxy", proxy])
    for attempt in range(4):
        response = subprocess.run([*args, API + "?" + urlencode(params)], capture_output=True)
        if response.returncode == 0:
            break
        if attempt == 3:
            raise OSError(f"Download {start_ms} failed: {response.stderr.decode(errors='replace')}")
        time.sleep(2 ** attempt)
    reader = csv.reader(io.StringIO(response.stdout.decode("utf-8-sig")))
    assert next(reader) == COLUMNS
    rows = list(reader)
    if not 0 < len(rows) < params["$limit"]:
        raise ValueError(f"Incomplete chunk {start_ms} ({len(rows)} rows)")
    with gzip.open(dest.with_suffix(".partial"), "wt", newline="", encoding="utf8") as out:
        writer = csv.writer(out)
        writer.writerow(COLUMNS)
        writer.writerows(rows)
    dest.with_suffix(".partial").replace(dest)


def main(folder):
    folder.mkdir(exist_ok=True, parents=True)
    manifest = []
    for window in STARTS:
        part = folder / str(window)
        part.mkdir(exist_ok=True)
        for offset in range(0, WINDOW_S, CHUNK_S):
            start = FIRST_MS + (window + offset) * 1000
            dest = part / f"{start}.csv.gz"
            if not dest.exists():
                fetch_chunk(start, start + CHUNK_S * 1000, dest)
            with gzip.open(dest, "rb") as f:
                data = f.read()
            manifest.append(dict(start_ms=start, raw_rows=len(data.splitlines()) - 1,
                                 sha256=hashlib.sha256(data).hexdigest()))
            print(window, offset, manifest[-1]["raw_rows"], flush=True)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    main(parser.parse_args().folder)
