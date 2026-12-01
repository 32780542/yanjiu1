"""Independent rank/label replay. Reads the two cached windows and the compact ledger."""
import argparse
from bisect import bisect_left,bisect_right
from collections import Counter,defaultdict
import csv
import gzip
import hashlib
import json
from math import inf
from pathlib import Path

from measure import HERE,FIRST_MS,load
from local_gap import Body,plan_gap


def enumerate_pairs(frame):
    cols=defaultdict(list)
    for i,c in frame.items():
        if 1<=c.lane<=5:
            cols[c.lane].append((c.x,i))
    for col in cols.values():
        col.sort()
    for lane,col in cols.items():
        for x,r in col:
            if frame[r].cls!=2:
                continue
            for side in (lane-1,lane+1):
                stream=cols.get(side,[])
                j=bisect_left(stream,(x,-inf))
                if j==len(stream):
                    continue
                y,e=stream[j]
                if y==x or y-x>25 or frame[e].cls!=2 or (j+1<len(stream) and stream[j+1][0]==y):
                    continue
                k=bisect_right(col,(y,inf))-1
                if k>=0 and col[k]==(x,r) and not (k>0 and col[k-1][0]==x):
                    yield r,e


def action(frames,t,r,e):
    series=[frames[t+100*j] for j in range(41)]
    if any(e not in f or r not in f for f in series):
        return "unknown"
    src,goal=series[0][e].lane,series[0][r].lane
    lanes=[f[e].lane for f in series]
    if any(f[r].lane!=goal for f in series) or any(abs(m-n)>1 for m,n in zip(lanes,lanes[1:])):
        return "unknown"
    uncertain=False
    for k in range(1,41):
        if lanes[k]!=goal or lanes[k-1]==goal:
            continue
        if lanes[k-1]!=src or len(lanes[k:k+6])<6 or set(lanes[k:k+6])!={goal}:
            uncertain=True
            continue
        rear=[]
        for f in series[k:k+6]:
            xe=f[e].x
            if f[r].x>xe:
                rear.append("behind")
                continue
            rank=sorted((c.x,i) for i,c in f.items() if i!=e and c.lane==goal and c.x<=xe)
            if not rank or rank[-1][0]==xe or (len(rank)>1 and rank[-2][0]==rank[-1][0]):
                rear.append("unknown")
            else:
                rear.append(rank[-1][1])
        if set(rear)=={r}:
            return "entry"
        if "unknown" in rear or len(set(rear))!=1:
            uncertain=True
    return "unknown" if uncertain else "no_entry"


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("cache",type=Path)
    args=parser.parse_args()
    with gzip.open(HERE/"observed/pairs.csv.gz","rt") as stream:
        rows=list(csv.DictReader(stream))
    h=hashlib.sha256((HERE/"protocol.json").read_bytes()).hexdigest()
    assert h==json.loads((HERE/"observed/manifest.json").read_text())["protocol_sha256"]
    for w in (960,1860):
        frames,_=load(args.cache/str(w))
        first={}
        for off in range(0,296,5):
            t=FIRST_MS+(w+off)*1000
            for r,e in enumerate_pairs(frames[t]):
                first.setdefault((r,e),off)
        wr=[row for row in rows if int(row["window"])==w]
        assert len(first)==len(wr)
        for row in wr:
            r,e,off=map(int,(row["r"],row["e"],row["offset_s"]))
            assert first.pop((r,e))==off
            t=FIRST_MS+(w+off)*1000
            assert action(frames,t,r,e)==row["outcome"]
            fr=frames[t]
            rc=fr[r]
            own=sorted((c.x,i) for i,c in fr.items() if i!=r and c.lane==rc.lane)
            def bound(positive,limit):
                available=[(abs(x-rc.x),i) for x,i in own if
                           0<=(x-rc.x)*(1 if positive else -1)<=limit]
                available.sort()
                if not available:
                    return None
                if available[0][0]==0 or (len(available)>1 and available[1][0]==available[0][0]):
                    return "tie"
                return available[0][1]
            f,b=bound(True,200),bound(False,100)
            assert (row["front"],row["back"])==tuple("" if i is None else str(i) for i in (f,b))
            if "tie" in (f,b) or any(fr[i].cls!=2 for i in (f,b) if i is not None):
                assert row["prediction"]=="unavailable"
            else:
                def relative(i):
                    return None if i is None else Body(fr[i].x-rc.x,fr[i].v)
                p=plan_gap(rc.v,relative(e),relative(f),relative(b))
                assert row["prediction"]==("feasible" if p.feasible else "infeasible")
                assert p.reason==row["model_reason"]
    with (HERE/"observed/counts.csv").open() as f:
        for row in csv.DictReader(f):
            fields=[k for k in ("window","band","prediction") if row[k]]
            group=[x for x in rows if all(x[k]==row[k] for k in fields)]
            labels=Counter(x["outcome"] for x in group)
            assert len(group)==int(row["candidates"])
            assert all(labels[k]==int(row[k]) for k in ("entry","no_entry","unknown"))
    print(len(rows),"first eligible ordered pairs, four-second labels, and every subgroup count verified")


if __name__=="__main__":
    main()
