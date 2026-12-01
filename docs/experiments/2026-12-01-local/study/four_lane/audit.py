"""Validate each physical tape, six archived trajectories and the offline routing witness."""
import argparse
from collections import defaultdict,Counter
import csv
import gzip
from hashlib import sha256
from io import StringIO
import json
from math import floor
from pathlib import Path
from zipfile import ZipFile

from adapter import HERE,tape


def write(out,name,rows):
    with (out/name).open("w",newline="",encoding="utf8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def archive(file,rec):
    k=rec["k"]
    frames=defaultdict(dict)
    ids=sorted(rec["burdens"])
    with ZipFile(file) as z:
        assert sha256(z.read("input.json")).hexdigest()==rec["input"]
        data=gzip.decompress(z.read("samples.csv.gz")).decode()
    prev={}
    jumps=defaultdict(list)
    for r in csv.DictReader(StringIO(data)):
        i=r["id"]
        y=float(r["y"])
        t=round(float(r["t"])*10)
        z=y/3.3
        lane=prev.get(i,int(r["lane"])) if abs(z-round(z))<1e-6 else int(y//3.3)
        if i in prev and prev[i]!=lane:
            assert abs(lane-prev[i])==1
            jumps[i].append(t)
        prev[i]=lane
        frames[t][i]=(float(r["x"]),y,lane,float(r["speed"]),r["edge"])
    times=[]
    for name,threshold,m in (("up",1245,4),("neck",2045,3),("out",3120,4)):
        t=next(t for t,fr in frames.items() if len(fr)==k and max(x[0] for x in fr.values())>=threshold)
        times.append(t)
        snap=rec["snapshots"][name]
        assert t==round(10*snap["t"])
        spells=[]
        for j in range(t-10,t+1):
            fr=list(frames[j].values())
            if len(fr)!=k:
                spells.append(False)
                continue
            counts=[sum(r[2]==l for r in fr) for l in range(4)]
            ok=counts==[k//m]*m+[0]*(4-m)
            speeds=[r[3] for r in fr]
            D=5.5+.85*sum(speeds)/k
            xs=[]
            for l in range(4):
                for rank,x in enumerate(sorted((r[0] for r in fr if r[2]==l),reverse=True)):
                    xs.append(x+D*(rank+(l%2)*.5))
            fit=max(abs(x-sum(xs)/k) for x in xs)
            max_lat=max(abs(y-3.3*(lane+.5)) for _,y,lane,_,_ in fr)
            spells.append(ok and {r[4] for r in fr}=={name} and max(speeds)-min(speeds)<=1 and max_lat<=.1 and fit<=2)
            if j==t:
                assert counts==snap["counts"] and abs(fit-snap["max_fit"])<=.000006
        assert all(spells)==snap["stable"]
    for i in ids:
        bounds=[sum(j<=t for j in jumps[i]) for t in times]
        v=[bounds[0],bounds[1]-bounds[0],bounds[2]-bounds[1],len(jumps[i])-bounds[2]]
        assert v==rec["burdens"][i]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("data",type=Path)
    parser.add_argument("--tables",type=Path)
    args=parser.parse_args()
    root=args.data.resolve()
    cases={f.stem:json.loads(f.read_text()) for f in (root/"cases").glob("*.json")}
    assert len(cases)==54
    example={(0,0,0):2,(0,0,1):1,(1,0,0):1,(1,1,2):2,(2,1,1):2,(2,2,3):1,(3,2,2):1,(3,2,3):2}
    for k in (12,24):
        scale=k//12
        totals=[sum(n*scale for p,n in example.items() if p[a]==j) for a in range(3) for j in range(4)]
        assert totals==[k//4]*4+[k//3]*3+[0]+[k//4]*4
        moves=[abs(a-b)+abs(b-c) for (a,b,c),n in example.items() for _ in range(n*scale)]
        assert (sum(moves),max(moves),sum(i>=2 for i in moves))==(k,2,k//6)
    groups=defaultdict(list)
    stages=[]
    individuals=[]
    inputs=[]
    summaries=[]
    for label,r in cases.items():
        k,m,d,seed,kind=[r[key] for key in ("k","m","spacing","seed","kind")]
        inp=tape(m,k,d,seed,kind)
        body=json.dumps(inp,ensure_ascii=False,allow_nan=False,indent=2)+"\n"
        assert r["input"] in {sha256(body.replace("\n",eol).encode()).hexdigest() for eol in ("\n","\r\n")}
        if m==4:
            group=(k,d,seed,kind)
            if group not in groups:
                inputs.extend(dict(k=k,spacing=d,seed=seed,kind=kind,**car) for car in inp)
            groups[group].append(r)
            sums=[a+b for pre,a,b,post in r["burdens"].values()]
            assert (sum(sums),max(sums),sum(x>=2 for x in sums))==(r["C"],r["B"],r["R"])
            stages.extend(dict(case=label,stage=name,**{k:("/".join(map(str,v)) if k=="counts" else v)
                for k,v in metrics.items()}) for name,metrics in r["snapshots"].items())
            individuals.extend(dict(case=label,car=car,formation=x[0],contract=x[1],expansion=x[2],after=x[3])
                               for car,x in r["burdens"].items())
            summaries.append(dict(case=label,**{k:r[k] for k in ("k","spacing","seed","kind","mode","simultaneous",
                "arrived","collisions","teleports","counts_target","strict","C","B","R")}))
        if (root/(label+".zip")).exists():
            archive(root/(label+".zip"),r)
    assert len(groups)==16 and all(len(g)==3 and len({r["first_frame"] for r in g})==1 for g in groups.values())
    for m in ("baseline","geometry","cropped"):
        group=[r for r in cases.values() if r["m"]==3 and r["mode"]==m]
        assert len(group)==2 and len({r["trajectory"] for r in group})==1
    if args.tables:
        args.tables.mkdir(parents=True,exist_ok=False)
        for name,rows in (("runs.csv",summaries),("stages.csv",stages),("per_vehicle.csv",individuals),("inputs.csv",inputs)):
            write(args.tables,name,rows)
    print("54 physical tapes and records, 6 full trajectories, 3 compatibility pairs, 2 optimal witnesses verified")


if __name__=="__main__":
    main()
