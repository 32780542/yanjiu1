"""Equal-tape paired directions and pooled counts for the measured traffic conditions."""
from collections import Counter,defaultdict
import argparse
import csv
import gzip
from pathlib import Path
from statistics import median


METRICS=("req_formed","req_both","nat_formed","nat_neck","nat_out","nat_both","up_good_windows",
         "neck_good_windows","out_good_windows","all_crossings","neck_repeat_vehicles",
         "out_repeat_vehicles","neck_reversal_events","out_reversal_events","arrived","collision","teleports")


def table(p):
    opener=gzip.open if p.suffix==".gz" else open
    with opener(p,"rt",encoding="utf8") as f:
        return list(csv.DictReader(f))


def write(p,rows):
    with p.open("w",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)


def summarize(folder):
    pairs=table(folder/"same_tape_pairs.csv")
    events=table(folder/"all_receptions.csv.gz")
    groups=defaultdict(list)
    egroups=defaultdict(list)
    for row in pairs:
        groups[row["flow"]].append(row)
        groups["pooled"].append(row)
    for e in events:
        egroups[e["flow"]].append(e)
        egroups["pooled"].append(e)
    stats=[]
    flows=[]
    clearances=[]
    for flow,rows in sorted(groups.items()):
        case_keys={(r["seed"],r["flow"]) for r in rows}
        es=[e for e in egroups[flow] if (e["seed"],e["flow"]) in case_keys]
        sums={k:sum(int(r[k]) for r in rows) for k in
              ("starts","unique_directed_pairs","first_command_lower","hold_ticks","source_already_moving",
               "new_motion","target_centered","ahead_center","strict","strict_by4","strict_start_by3_end_by4_2",
               "unknown","ended_no_completion","wrong_direction","aborted","centered_not_strict")}
        assert sums["starts"]==len(es)
        strict=[e for e in es if e["strict"]=="True"]
        assert sums["strict"]==len(strict)
        first_cap=[e for e in es if e["lowers_first_command"]=="True"]
        raw_unknown=sums["source_already_moving"]+sums["unknown"]
        flows.append(dict(flow=flow,paired_tapes=len(rows),**sums,
            on_first_lowered_strict=sum(e["strict"]=="True" for e in first_cap),
            unknown_or_preexisting=raw_unknown,
            median_strict_completion_s=median(float(e["center"])-float(e["t"]) for e in strict) if strict else None,
            median_strict_min_rear_m=median(float(e["min_rear"]) for e in strict) if strict else None,
            median_planned_brake=median(float(e["brake"]) for e in es) if es else None))
        for gap_low in (True,False):
            group=[e for e in es if (float(e['initial_dx']) < 8.) == gap_low]
            lower=[e for e in group if e['lowers_first_command']=='True']
            clearances.append(dict(flow=flow,initial_reference_gap='under_8m' if gap_low else 'at_least_8m',starts=len(group),
                centered=sum(bool(e['center']) for e in group),strict=sum(e['strict']=='True' for e in group),
                first_lower=len(lower),strict_if_first_lower=sum(e['strict']=='True' for e in lower),
                unknown_or_preexisting=sum(e['outcome']=='already_moving' or e['outcome'].startswith('unknown') for e in group)))
        for metric in METRICS:
            a=[int(r["geometry_"+metric]) for r in rows]
            b=[int(r["gap_"+metric]) for r in rows]
            delta=[y-x for x,y in zip(a,b)]
            stats.append(dict(flow=flow,metric=metric,tapes=len(rows),geometry_total=sum(a),gap_total=sum(b),
                difference_total=sum(delta),median_pair_difference=median(delta),
                increase=sum(x>0 for x in delta),tie=sum(x==0 for x in delta),decrease=sum(x<0 for x in delta)))
    write(folder/"flow_trigger_summary.csv",flows)
    write(folder/"flow_traffic_summary.csv",stats)
    write(folder/"initial_gap_summary.csv",clearances)
    print("paired groups",len(pairs),"total successful trigger episodes",sum(e["strict"]=="True" for e in events))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("tables",type=Path)
    summarize(p.parse_args().tables)
