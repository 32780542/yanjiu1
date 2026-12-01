"""Pair finalized same-input cases, preserving conditional denominators and trigger identities."""
import argparse
from collections import Counter,defaultdict
from contextlib import contextmanager
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"corridor/open_flow/long_validation"))
import analyze

TRAFFIC=("requested","entered","arrived","not_entered","left_in_road","collision","teleports",
         "req_total","req_formed","req_neck","req_out","req_both",
         "nat_formed","nat_neck","nat_out","nat_both","up_good_windows","neck_good_windows","out_good_windows",
         "up_eligible_windows","neck_eligible_windows","out_eligible_windows","all_crossings",
         "neck_cross","out_cross","neck_repeat_vehicles","out_repeat_vehicles",
         "neck_reversal_events","out_reversal_events","neck_indiv_max","out_indiv_max")


@contextmanager
def control_directory(path):
    if path.is_dir():
        yield path
        return
    with TemporaryDirectory(dir=HERE) as tmp, ZipFile(path) as source:
        root=Path(tmp)
        for seed in range(120201,120209):
            for flow in (1500,1750,2000):
                case=f'f{flow}_s{seed}_geometry'
                destination=root/'cases'/case
                for filename in ('case.json','cohorts.csv.gz','vehicles.csv.gz','natural_good.csv.gz'):
                    member=f'{case}/{filename}'
                    if member in source.namelist():
                        destination.mkdir(exist_ok=True,parents=True)
                        (destination/filename).write_bytes(source.read(member))
        yield root


def table(p):
    with gzip.open(p,"rt",encoding="utf-8") as f:
        return list(csv.DictReader(f))


def emit(path,rows):
    cols=list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,cols)
        w.writeheader()
        w.writerows(rows)


def summarize(gaps,controls,out):
    out.mkdir(parents=True,exist_ok=True)
    fields=[]
    cov=[]
    contrasts=[]
    entries=[]
    burdens=[]
    counts=[]
    triggers=[]
    modes=[]
    checkpoint=[]
    for leaf in sorted((gaps/"cases").glob("*_geometry_gap")):
        if not (leaf/"case.json").is_file():
            continue
        status=json.loads((leaf/"case.json").read_bytes())
        tags=dict(flow=status["flow"],seed=status["seed"])
        control=controls/"cases"/leaf.name.removesuffix("_gap")
        cf=control/"case.json"
        checkpoint.append(dict(**tags,control_available=cf.is_file()))
        logs=json.loads((leaf/"trigger_counts.json").read_bytes())
        events=table(leaf/"receptions.csv.gz")
        assert len(events)==logs["calls"].get("gap_start",0)
        names=Counter(r["outcome"] for r in events)
        assert names==logs["outcomes"]
        for r in events:
            assert 0<=float(r["initial_dx"])<=25 and 0<float(r["brake"])<=2.000001
            assert r["e"]!=r["r"] and r["source"]!=r["target"]
            if r["strict"]=="True":
                assert r["center"] and float(r["min_rear"])>=8.-1e-6
                assert not r["min_other"] or float(r["min_other"])>=8.-1e-6
                assert r["r_occupies"]==r["direct_throughout"]==r["ahead_at_center"]=="True"
            triggers.append(dict(**tags,**r))
        sums=dict(starts=len(events),unique_directed_pairs=len({(r["r"],r["e"]) for r in events}),
            receivers=len({r["r"] for r in events}),entrants=len({r["e"] for r in events}),
            first_command_lower=logs["first_command_lower"],hold_ticks=logs["calls"].get("gap_hold",0),
            source_already_moving=names["already_moving"],new_motion=sum(bool(r["motion"]) for r in events),
            target_centered=sum(bool(r["center"]) for r in events),ahead_center=sum(r["ahead_at_center"]=="True" for r in events),
            strict=names["strict"],strict_by4=sum(r["strict"]=="True" and float(r["center"])-float(r["t"])<=4.000001
                for r in events),strict_start_by3_end_by4_2=sum(r["strict"]=="True" and float(r["motion"])-float(r["t"])<=3.000001
                and float(r["center"])-float(r["t"])<=4.200001 for r in events),
            unknown=sum(v for key,v in names.items() if key.startswith("unknown")),
            ended_no_completion=names["no_completion_by_6s"],wrong_direction=names["wrong_direction"],
            aborted=names["aborted_to_source"],centered_not_strict=names["centered_but_not_strict"])
        counts.append(dict(**tags,**sums))
        exp=analyze.summarize(leaf)
        if not cf.is_file():
            continue
        base=analyze.summarize(control)
        assert base[0]["hash"]==exp[0]["hash"]
        for bundle in (base,exp):
            modes.append({k:v for k,v in bundle[0].items() if k in ["flow","seed","mode","hash","stop_reason",*TRAFFIC]})
        differences,overlap,received,burden=analyze.pairs(base,exp)
        contrasts.extend(differences)
        cov.extend(overlap)
        entries.append(received)
        burdens.extend(burden)
        a,b=base[0],exp[0]
        row=dict(**tags,hash=a["hash"],**sums)
        for k in TRAFFIC:
            row["geometry_"+k]=a[k]
            row["gap_"+k]=b[k]
            row["delta_"+k]=b[k]-a[k]
        fields.append(row)
    for name,rows in (("pair_status",checkpoint),("same_tape_pairs",fields),("traffic_by_mode",modes),
            ("trigger_cases",counts),("same_six",cov),("paired_entry",entries),("burden_pairs",burdens),
            ("traffic_differences",contrasts)):
        emit(out/(name+".csv"),rows)
    with gzip.open(out/"all_receptions.csv.gz","wt",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in triggers for k in r)))
        w.writeheader()
        w.writerows(triggers)
    print("completed",len(counts),"paired",len(fields),"starts",sum(x["starts"] for x in counts),"strict",sum(x["strict"] for x in counts))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("gaps",type=Path)
    p.add_argument("controls",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    with control_directory(args.controls) as controls:
        summarize(args.gaps,controls,args.out)
