"""Verify pairing and independently recompute strict merges and playback residuals."""
import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter,defaultdict
from math import sqrt
from pathlib import Path

HERE=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path)
    args=parser.parse_args()
    if args.cache:
        source={r["start_ms"]:r["sha256"] for r in json.loads((args.cache/"manifest.json").read_text())}
        count=0
        for window in ("960","1860"):
            for p in (args.cache/window).glob("*.csv.gz"):
                assert hashlib.sha256(gzip.decompress(p.read_bytes())).hexdigest()==source[int(p.name.split(".")[0])]
                count+=1
        assert count==30
    cases=json.loads((HERE/"selected/cases.json").read_text())
    selected={r["case"] for r in cases if r["status"]=="ready"}
    groups=defaultdict(dict)
    with gzip.open(HERE/"physical-results/trajectories.csv.gz","rt") as f:
        for r in csv.DictReader(f):
            key=r["case"],r["mode"]
            groups[key].setdefault(float(r["t"]),{})[r["role"]]={k:float(r[k]) for k in ("x","y","v","vy","v_request")}
    with (HERE/"physical-results/outcomes.csv").open() as f:
        outcomes={(r["case"],r["mode"]):r for r in csv.DictReader(f)}
    with gzip.open(HERE/"selected/source_tracks.csv.gz","rt") as f:
        source_tracks={(r["case"],r["role"],int(r["tick"])):r for r in csv.DictReader(f)}
    results=Counter()
    for case in sorted(selected):
        first=None
        for mode in ("passive","constant","variable"):
            key=case,mode
            o=outcomes[key]
            assert o["status"]=="observed"
            ts=groups[key]
            snapshot={role:(data["x"],data["y"],data["v"]) for role,data in ts[0].items()}
            if first is None:
                first=snapshot
            assert snapshot==first
            moving=False
            completed=False
            minimum=None
            residuals=[]
            for t,frame in sorted(ts.items()):
                e,r=frame["entrant"],frame["receiver"]
                for role,data in frame.items():
                    if role!="receiver" and t>0:
                        field=float(source_tracks[case,role,round(t*10)]["speed"])
                        assert abs(data["v_request"]-field)<1e-6
                        residuals.append((data["v"]-field)**2)
                if completed:
                    continue
                moving=moving or abs(e["y"]-4.95)>.01
                if moving:
                    gap=e["x"]-r["x"]
                    if "leader" in frame:
                        gap=min(gap,frame["leader"]["x"]-e["x"])
                    if "follower" in frame:
                        gap=min(gap,abs(frame["follower"]["x"]-e["x"]))
                    minimum=gap if minimum is None else min(minimum,gap)
                completed=abs(e["y"]-1.65)<.05 and abs(e["vy"])<.05
            strict=completed and minimum is not None and minimum>=8.-1e-6
            assert (o["strict_ahead"]=="True")==strict and o["collisions"]==o["teleports"]=="0"
            assert abs(sqrt(sum(residuals)/len(residuals))-float(o["external_v_rmse"]))<1e-6
            results[mode]+=int(strict)
        assert len({outcomes[case,m]["source_hash"] for m in ("passive","constant","variable")})==1
        assert len({outcomes[case,m]["initial_hash"] for m in ("passive","constant","variable")})==1
    assert len(cases)==18 and len(selected)==16 and len(outcomes)==48
    print("18 prespecified inputs, 16 complete pairs, 48 outcomes independently replayed",dict(results))


if __name__=="__main__":
    main()
