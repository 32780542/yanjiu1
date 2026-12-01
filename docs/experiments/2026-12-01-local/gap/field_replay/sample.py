"""Apply the frozen stratified sampling rule, then inspect the selected tracks."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"field"))
from validate import FOOT, FIRST_MS, load_window, observed_pairs


def read_slice(folder, times):
    rows={}
    bad=set()
    for path in sorted(folder.glob("*.csv.gz")):
        with gzip.open(path,"rt",encoding="utf-8") as f:
            for r in csv.DictReader(f):
                t=int(r["global_time"])
                if t not in times:
                    continue
                i=int(r["vehicle_id"])
                if times[t] is not None and i not in times[t]:
                    continue
                val=(float(r["local_y"])*FOOT,float(r["v_vel"])*FOOT,int(r["lane_id"]))
                k=t,i
                if k in rows and rows[k]!=val:
                    bad.add(k)
                rows[k]=val
    return rows,bad


def select(folder,window):
    start=FIRST_MS+1000*window
    frames,_=load_window(folder)
    times={start+i*1000:None for i in range(10,281,10)}
    raw,bad=read_slice(folder,times)
    choices=defaultdict(list)
    for t in times:
        frame=frames[t]
        grouped=defaultdict(list)
        for i,c in frame.items():
            grouped[c.lane].append(i)
        for r,e in observed_pairs(frame):
            if (t,r) in bad or (t,e) in bad:
                continue
            x=raw[t,r][0]
            dx=raw[t,e][0]-x
            if not 0<=dx<16:
                continue
            band=0 if dx<4 else 1 if dx<8 else 2
            lane=grouped[frame[r].lane]
            front=min((i for i in lane if raw[t,i][0]>x),key=lambda i:raw[t,i][0],default=None)
            rear=max((i for i in lane if raw[t,i][0]<x),key=lambda i:raw[t,i][0],default=None)
            off=(t-start)//1000
            for geo,third in (("pair",None),("front",front),("rear",rear)):
                if geo!="pair" and (third is None or not frame[third].passenger or (t,third) in bad
                    or abs(raw[t,third][0]-x)>60 or (geo=="front" and raw[t,third][0]<=raw[t,e][0])):
                    continue
                key=f"field-replay-1|{window}|{off}|{r}|{e}|{third or 0}|{geo}"
                h=hashlib.sha256(key.encode()).hexdigest()
                ids={"receiver":r,"entrant":e}
                if geo!="pair":
                    ids["leader" if geo=="front" else "follower"]=third
                choices[band,geo].append((h,t,ids))
    out=[]
    used=set()
    for band in range(3):
        for geo in ("pair","front","rear"):
            seq=sorted(choices[band,geo],key=lambda c:c[0])
            selected=next(((h,t,ids) for h,t,ids in seq if used.isdisjoint(ids.values())),None)
            row=dict(case=f"{window}-{band}-{geo}",window=window,band=band,geometry=geo,pool=len(seq))
            if selected is None:
                out.append(dict(row,status="no_candidate"))
                continue
            h,t,ids=selected
            used.update(ids.values())
            out.append(dict(row,t=t,ids=ids,sampling_hash=h,status="selected"))
    return out


def verify(folder,selected):
    times=defaultdict(set)
    for row in selected:
        if row["status"]=="selected":
            for role,i in row["ids"].items():
                for j in range(-10,1 if role=="receiver" else 61):
                    times[row["t"]+100*j].add(i)
    raw,bad=read_slice(folder,times)
    traces=[]
    for row in selected:
        if row["status"]!="selected":
            continue
        t=row["t"]
        noise=set()
        failures=set()
        local=[]
        for role,i in row["ids"].items():
            js=range(-10,1 if role=="receiver" else 61)
            obs=[]
            for j in js:
                k=t+j*100,i
                if k not in raw or k in bad:
                    failures.add("duplicate_conflict" if k in bad else "missing")
                    continue
                x,v,l=raw[k]
                if not math.isfinite(x) or not 0<=v<=33.3:
                    failures.add("invalid_measurement")
                obs.append((j,x,v,l))
                local.append(dict(case=row["case"],role=role,tick=j,front_x=x,speed=v,lane=l))
            future=[o for o in obs if o[0]>=0]
            if len(future)>1:
                if len({o[3] for o in future})>1:
                    noise.add("source_lane_changed")
                if max(abs(b[2]-a[2])/.1 for a,b in zip(future,future[1:]))>4.5+1e-9:
                    noise.add("accel_above_4.5")
                integral=0
                for j,x,v,l in future[1:]:
                    integral+=v*.1
                    if abs(x-future[0][1]-integral)>1:
                        noise.add("position_speed_drift_above_1m")
        row["status"]="ready" if not failures else "+".join(sorted(failures))
        row["flags"]="|".join(sorted(noise))
        if not failures:
            traces.extend(local)
    return traces


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("data",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    cases=[]
    trace=[]
    for window in (960,1860):
        chosen=select(args.data/str(window),window)
        trace+=verify(args.data/str(window),chosen)
        cases+=chosen
    (args.output/"cases.json").write_text(json.dumps(cases,indent=2),encoding="utf-8")
    with gzip.open(args.output/"source_tracks.csv.gz","wt",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=trace[0].keys())
        w.writeheader()
        w.writerows(trace)
    print(f"{len(cases)} prespecified strata, {sum(r['status']=='ready' for r in cases)} replayable inputs")


if __name__=="__main__":
    main()
