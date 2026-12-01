"""Offline three-section geometry and per-car physical crossings from world coordinates."""
from collections import Counter
from hashlib import sha256
from itertools import groupby
from math import floor
import csv
import gzip
import json


def score(folder,m):
    details=json.loads((folder/"result.json").read_text())
    tape=json.loads((folder/"input.json").read_text())
    ids=sorted(r["vehicle_id"] for r in tape)
    k=len(ids)
    by_id=dict.fromkeys(ids,0)
    prev={}
    stable=Counter()
    ever=set()
    snapshots={}
    counters={}
    first_frame=None
    trajectory=sha256()
    for_stage=(("up",1245,m),("neck",2045,m-1),("out",3120,m))
    with gzip.open(folder/"samples.csv.gz","rt") as fp:
        for t,rows in groupby(csv.DictReader(fp),key=lambda r:float(r["t"])):
            cars=[]
            for row in rows:
                ident=row["id"]
                x,y,v=float(row["x"]),float(row["y"]),float(row["speed"])
                z=y/3.3
                lane=prev.get(ident,int(row["lane"])) if abs(z-round(z))<1e-6 else floor(z)
                assert 0<=lane<m and abs(lane-prev.get(ident,lane))<=1
                by_id[ident]+=abs(lane-prev.get(ident,lane))
                prev[ident]=lane
                cars.append((ident,row["edge"],x,y,v,lane,row["vy"]))
            trajectory.update(repr((t,sorted(cars))).encode())
            if first_frame is None:
                first_frame=sha256(repr(sorted(cars)).encode()).hexdigest()
            if len(cars)!=k:
                stable.clear()
                continue
            xlead=max(row[2] for row in cars)
            active="up" if xlead<1250 else "neck" if xlead<2050 else "out"
            for stage,threshold,lanes in for_stage:
                if stage!=active and (stage in snapshots or xlead<threshold):
                    continue
                pop=tuple(sum(c[5]==i for c in cars) for i in range(m))
                target=tuple([k//lanes]*lanes+[0]*(m-lanes))
                speed=[c[4] for c in cars]
                d=5.5+.85*sum(speed)/k
                errors=[]
                for phase in ((0,1) if lanes==2 else (0,)):
                    origins=[]
                    for j in range(m):
                        xs=sorted((c[2] for c in cars if c[5]==j),reverse=True)
                        origins.extend(x+d*(idx+((j+phase)%2)/2) for idx,x in enumerate(xs))
                    center=sum(origins)/k
                    errors.append(max(abs(x-center) for x in origins))
                fit=min(errors)
                spread=max(speed)-min(speed)
                lat=max(abs(c[3]-(c[5]+.5)*3.3) for c in cars)
                correct_edge=all(c[1]==stage for c in cars)
                good=correct_edge and pop==target and fit<=2 and spread<=1 and lat<=.1
                stable[stage]=stable[stage]+1 if good and stage==active else 0
                if stable[stage]>=11:
                    ever.add(stage)
                if stage not in snapshots and xlead>=threshold:
                    snapshots[stage]=dict(t=t,counts=list(pop),all_on_edge=correct_edge,
                        balanced=pop==target,max_fit=round(fit,5),speed_range=round(spread,5),
                        lateral_error=round(lat,5),stable=stable[stage]>=11)
                    counters[stage]=by_id.copy()
    burdens={}
    for ident in ids:
        before=counters.get("up",{}).get(ident)
        mid=counters.get("neck",{}).get(ident)
        end=counters.get("out",{}).get(ident)
        burdens[ident]=[before,mid-before if mid is not None and before is not None else None,
                        end-mid if end is not None and mid is not None else None,
                        by_id[ident]-end if end is not None else None]
    complete=len(snapshots)==3
    v=[x[1]+x[2] for x in burdens.values()] if complete else []
    return dict(input=details["input_sha256"],first_frame=first_frame,trajectory=trajectory.hexdigest(),
                simultaneous=set(details["entered"].values())=={.1},arrived=len(details["arrived"]),
                collisions=len(details["collisions"]),teleports=len(details["teleports"]),stop=details["stop_s"],
                snapshots=snapshots,ever=sorted(ever),burdens=burdens,counts_target=complete and all(
                    s["balanced"] for s in snapshots.values()),strict=complete and all(s["stable"] for s in snapshots.values()),
                C=sum(v) if v else None,B=max(v) if v else None,R=sum(i>=2 for i in v) if v else None)
