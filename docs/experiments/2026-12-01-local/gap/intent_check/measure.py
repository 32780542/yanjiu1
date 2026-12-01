"""Prospective local-geometry snapshots, retrospective four-second action labels."""
import argparse
from collections import Counter,defaultdict
import csv
import gzip
import hashlib
import json
from math import isfinite
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent),str(HERE.parent/"observed_merges"),str(HERE.parents[1]/"field")]
from events import load
from fetch import FIRST_MS
from local_gap import Body,plan_gap

TIE="tie"


def nearest(items,x,sign,limit):
    ahead=[((c.x-x)*sign,i) for i,c in items if 0<=(c.x-x)*sign<=limit]
    if not ahead:
        return None
    ahead.sort()
    if ahead[0][0]==0 or (len(ahead)>1 and ahead[0][0]==ahead[1][0]):
        return TIE
    return ahead[0][1]


def candidates(frame,counts):
    lanes=defaultdict(list)
    for k,c in frame.items():
        if 1<=c.lane<=5:
            lanes[c.lane].append((k,c))
    for r,rc in frame.items():
        if rc.cls!=2 or not 1<=rc.lane<=5:
            continue
        for side in (rc.lane-1,rc.lane+1):
            if not 1<=side<=5:
                continue
            counts["receiver_side_snapshots"]+=1
            e=nearest(lanes[side],rc.x,1,25)
            if e is None or e==TIE or frame[e].cls!=2:
                continue
            counts["adjacent_passenger_within_25"]+=1
            if nearest(lanes[rc.lane],frame[e].x,-1,25)!=r:
                continue
            own=[p for p in lanes[rc.lane] if p[0]!=r]
            f=nearest(own,rc.x,1,200)
            b=nearest(own,rc.x,-1,100)
            counts["eligible_pair_snapshots"]+=1
            yield r,e,f,b


def predict(frame,r,e,f,b):
    if f==TIE or b==TIE:
        return "unavailable","neighbor_tie",None
    if any(frame[i].cls!=2 for i in (f,b) if i is not None):
        return "unavailable","neighbor_not_passenger",None
    if any(not 0<=frame[i].v<=33.3 or not isfinite(frame[i].x) for i in (r,e,f,b) if i is not None):
        return "unavailable","observation_outside_model",None
    rc=frame[r]
    def relative(i):
        return Body(frame[i].x-rc.x,frame[i].v) if i is not None else None
    p=plan_gap(rc.v,relative(e),relative(f),relative(b))
    return ("feasible" if p.feasible else "infeasible"),p.reason,p.brake


def classify(frames,t,e,r):
    future=[frames[t+100*k] for k in range(41)]
    if any(e not in fr or r not in fr for fr in future):
        return "unknown","missing_track",None
    if any(not isfinite(fr[e].x) or not isfinite(fr[r].x) for fr in future):
        return "unknown","invalid_position",None
    src,target=future[0][e].lane,future[0][r].lane
    if any(fr[r].lane!=target for fr in future):
        return "unknown","receiver_left_target_lane",None
    lanes=[fr[e].lane for fr in future]
    if any(abs(a-b)>1 for a,b in zip(lanes,lanes[1:])):
        return "unknown","lane_label_jump",None
    ambiguous=None
    observed_other=False
    for k in range(1,41):
        if lanes[k]!=target or lanes[k-1]==target:
            continue
        if lanes[k-1]!=src:
            ambiguous="entered_from_different_lane"
            continue
        if k+5>40:
            ambiguous="right_censored_entry"
            continue
        if any(l!=target for l in lanes[k:k+6]):
            ambiguous="transient_lane_label"
            continue
        ranks=[]
        for fr in future[k:k+6]:
            if fr[e].x<fr[r].x:
                ranks.append("behind_R")
            else:
                rows=[(i,c) for i,c in fr.items() if c.lane==target and i!=e]
                ranks.append(nearest(rows,fr[e].x,-1,float("inf")))
        if all(i==r for i in ranks):
            return "entry","stable_entry_in_front_of_R",round(.1*(k+5),1)
        if len(set(ranks))>1 or TIE in ranks or None in ranks:
            ambiguous="direct_rear_ambiguous"
        else:
            observed_other=True
    if ambiguous:
        return "unknown",ambiguous,None
    return "no_entry","other_position" if observed_other else "no_target_entry",None


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("cache",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    totals={}
    rows=[]
    for w in (960,1860):
        frames,_=load(args.cache/str(w))
        counts=Counter()
        used=set()
        for offset in range(0,296,5):
            t=FIRST_MS+(offset+w)*1000
            frame=frames[t]
            for r,e,f,b in candidates(frame,counts):
                if (r,e) in used:
                    counts["repeat_pair_snapshots"]+=1
                    continue
                used.add((r,e))
                forecast,why,brake=predict(frame,r,e,f,b)
                outcome,reason,finish=classify(frames,t,e,r)
                d=frame[e].x-frame[r].x
                band="0-8" if d<8 else "8-16" if d<16 else "16-25"
                rows.append(dict(window=w,offset_s=offset,r=r,e=e,source_lane=frame[e].lane,target_lane=frame[r].lane,
                                 front=f,back=b,dx=round(d,6),receiver_v=round(frame[r].v,6),
                                 entrant_v=round(frame[e].v,6),band=band,prediction=forecast,model_reason=why,
                                 brake=brake,outcome=outcome,label_reason=reason,confirmed_at=finish))
        totals[w]=dict(counts,unique_ordered_pairs=len(used))
    with gzip.open(args.output/"pairs.csv.gz","wt",encoding="utf-8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    (args.output/"manifest.json").write_text(json.dumps(dict(windows=totals,
        protocol_sha256=hashlib.sha256((HERE/"protocol.json").read_bytes()).hexdigest()),indent=2),encoding="utf-8")
    summary=[]
    for keyset in ((),("window",),("band",),("prediction",),("band","prediction"),("window","prediction")):
        groups=defaultdict(Counter)
        for x in rows:
            groups[tuple(x[k] for k in keyset)][x["outcome"]]+=1
        for key,c in groups.items():
            sel=dict(zip(keyset,key))
            summary.append(dict(stratify="+".join(keyset) or "all",window=sel.get("window",""),
                band=sel.get("band",""),prediction=sel.get("prediction",""),candidates=c.total(),
                known=c["entry"]+c["no_entry"],entry=c["entry"],no_entry=c["no_entry"],unknown=c["unknown"]))
    with (args.output/"counts.csv").open("w",encoding="utf-8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=summary[0])
        writer.writeheader()
        writer.writerows(summary)
    print(totals)
    print(summary[0])
    print(Counter(x["label_reason"] for x in rows))


if __name__=="__main__":
    main()
