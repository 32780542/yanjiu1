"""Recheck real event identity and independently score the native simulated motion."""
import argparse
from collections import Counter,defaultdict
import csv
import gzip
import hashlib
import json
from math import sqrt
from pathlib import Path
from statistics import median

from events import HERE,load


def check_source(cache,rows):
    manifest={r["start_ms"]:r["sha256"] for r in json.loads((cache/"manifest.json").read_text())}
    for window in (960,1860):
        files=list((cache/str(window)).glob("*.csv.gz"))
        assert len(files)==15
        for p in files:
            assert hashlib.sha256(gzip.decompress(p.read_bytes())).hexdigest()==manifest[int(p.name.split(".")[0])]
        frames,_=load(cache/str(window))
        used=set()
        for row in rows:
            if row["window"]!=window:
                continue
            p=row["roles"]
            assert used.isdisjoint(p.values())
            used.update(p.values())
            t=row["tau"]
            for dt in range(-3000,1001,100):
                frame=frames[t+dt]
                e,r=frame[p["entrant"]],frame[p["receiver"]]
                assert r.lane==row["target_lane"]
                assert e.lane==(r.lane if dt>=0 else row["old_lane"])
                if dt<=500:
                    behind=[(k,c) for k,c in frame.items() if c.lane==r.lane and c.x<e.x]
                    nearest=max(c.x for k,c in behind)
                    assert [k for k,c in behind if c.x==nearest]==[p["receiver"]]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cache",type=Path)
    args=parser.parse_args()
    ledger=json.loads((HERE/"selection/cases.json").read_text())
    rows=[r for r in ledger if r["status"]=="ready"]
    if args.cache:
        check_source(args.cache,rows)
    with gzip.open(HERE/"selection/source_tracks.csv.gz","rt") as f:
        source={(r["case"],r["role"],int(r["tick"])):float(r["speed"]) for r in csv.DictReader(f)}
    with (HERE/"replay-results/outcomes.csv").open() as f:
        outcomes={(r["case"],r["mode"]):r for r in csv.DictReader(f)}
    traces=defaultdict(lambda:defaultdict(dict))
    with gzip.open(HERE/"replay-results/trajectories.csv.gz","rt") as f:
        for r in csv.DictReader(f):
            traces[r["case"],r["mode"]][round(float(r["t"])*10)][r["role"]]={
                k:float(r[k]) for k in ("x","y","v","vy","v_request")}
    methods=("passive","constant","variable")
    counts={m:Counter() for m in methods}
    errors={m:[] for m in methods}
    latency={m:[] for m in methods}
    for r in rows:
        name=r["case"]
        initial=None
        assert len({outcomes[name,m]["initial_hash"] for m in methods})==1
        assert len({outcomes[name,m]["source_hash"] for m in methods})==1
        for m in methods:
            o=outcomes[name,m]
            assert o["status"]=="observed" and o["collisions"]==o["teleports"]=="0"
            seq=traces[name,m]
            assert set(seq)==set(range(61))
            state={k:(c["x"],c["y"],c["v"]) for k,c in seq[0].items()}
            if initial is None:
                initial=state
            assert state==initial
            gap_min=center=None
            moving=False
            residuals=[]
            active=False
            for tick,frame in sorted(seq.items()):
                e,receiver=frame["entrant"],frame["receiver"]
                active=active or receiver["v_request"]<state["receiver"][2]-1e-5
                for role,c in frame.items():
                    if role!="receiver" and tick>0:
                        ref=source[name,role,tick]
                        assert abs(ref-c["v_request"])<1e-6
                        residuals.append(c["v"]-ref)
                if center is None:
                    moving=moving or abs(e["y"]-4.95)>.01
                    if moving:
                        bounds=[e["x"]-receiver["x"]]
                        if "leader" in frame:
                            bounds.append(frame["leader"]["x"]-e["x"])
                        if "follower" in frame:
                            bounds.append(abs(frame["follower"]["x"]-e["x"]))
                        gap_min=min([gap_min] + bounds) if gap_min is not None else min(bounds)
                    if abs(e["y"]-1.65)<.05 and abs(e["vy"])<.05:
                        center=tick/10
            strict=center is not None and gap_min>=8-1e-6
            rmse=sqrt(sum(v*v for v in residuals)/len(residuals))
            assert abs(rmse-float(o["external_v_rmse"]))<1e-6
            assert (o["strict_ahead"]=="True")==strict
            counts[m].update(strict=int(strict),active=int(active),
                initial_gap_below_8=int(r["initial_gap"]<8),
                strict_in_below_8=int(r["initial_gap"]<8 and strict),
                external_error_above_half=int(max(map(abs,residuals))>.5))
            if strict:
                latency[m].append(center)
            errors[m]+=residuals
    for m in methods:
        counts[m]["pooled_external_speed_rmse"]=sqrt(sum(v*v for v in errors[m])/len(errors[m]))
        counts[m]["successful_center_time_median"]=median(latency[m])
    print(json.dumps(counts,indent=2))


if __name__=="__main__":
    main()
