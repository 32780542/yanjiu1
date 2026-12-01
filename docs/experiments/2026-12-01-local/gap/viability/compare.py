import argparse
import csv
import json
from collections import Counter
from itertools import product
from pathlib import Path
from fractions import Fraction
import sys

from braking import Situation, certify

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from local_gap import Body, plan_gap


def scenario(c):
    v = c["speed"]
    def body(side):
        dx = c.get(side+"_dx")
        return None if dx is None else (dx,v+c.get(side+"_dv",0))
    return Situation(v,body("entrant"),body("leader"),body("follower"))


def inputs():
    design = json.loads((HERE/"design.json").read_text(encoding="utf-8"))
    previous = json.loads((HERE.parent/"main-results/manifest.json").read_text(encoding="utf-8"))
    yield from (("original",c["name"],scenario(c)) for c in previous["cases"])
    grid = design["grid"]
    for v,dx,behind in product(grid["speed"],grid["entrant_dx"],grid["follower_dx"]):
        yield "grid",f"v{v}_x{dx}_b{behind}",Situation(v,(dx,v),None,None if behind is None else (behind,v))
    yield from (("edge",c["name"],scenario(c)) for c in design["edge_cases"])


def dump(value):
    if isinstance(value,Fraction):
        return str(value)
    raise TypeError(type(value))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path,help="New directory for regenerated tables")
    output=parser.parse_args().output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    rows = []
    proofbook = {}
    for cohort,name,s in inputs():
        body = lambda o: Body(*o) if o is not None else None
        old = plan_gap(s.speed,body(s.entrant),body(s.leader),body(s.follower))
        for a in [0.,.5]:
            label,details = certify(s,a)
            key = f"{cohort}/{name}/{a}"
            proofbook[key] = details
            rows.append(dict(cohort=cohort,case=name,uncertainty=a,constant=old.feasible,
                             variable=label,mesh=str(details.get("step","")),
                             proof_gap=details.get("proof_gap",""),min_margin=details.get("min_margin","")))
    with (output/"classifications.csv").open("w",encoding="utf-8",newline="") as f:
        w = csv.DictWriter(f,fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)
    (output/"certificates.json").write_text(json.dumps(proofbook,default=dump,indent=2),encoding="utf-8")
    for cohort in ("original","grid","edge"):
        for a in (0,.5):
            sel = [r for r in rows if r["cohort"]==cohort and r["uncertainty"]==a]
            print(cohort,a,dict(Counter(r["variable"] for r in sel)))
    print("constant false but variable witness:",
          [r["case"] for r in rows if r["cohort"]=="original" and not r["uncertainty"]
           and not r["constant"] and r["variable"]=="witness"])


if __name__=="__main__":
    main()
