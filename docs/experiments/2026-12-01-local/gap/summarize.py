"""Recompute reported counts from physical outcomes, keeping missing runs separate."""
import csv
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(folder):
    with (HERE/folder/"outcomes.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def tally(rows, prediction, observed):
    counts = dict.fromkeys(("TP", "FP", "TN", "FN"), 0)
    for r in rows:
        p = prediction(r)
        y = r[observed] == "True"
        counts[{(True,True):"TP",(True,False):"FP",(False,False):"TN",(False,True):"FN"}[p,y]] += 1
    return counts


def main():
    controlled, road, pulse = read("main-results"), read("deadline-01"), read("pulse-01")
    with (HERE/"main-results"/"trajectory.csv").open(encoding="utf-8") as f:
        final_frame = [r for r in csv.DictReader(f) if float(r["t"]) == 4.]
    result = dict(main={}, deadline={}, pulse={})
    for mode in ("safety_only","terminal","active"):
        rows = [r for r in controlled if r["mode"] == mode]
        result["main"][mode] = dict(n=len(rows), measured_slot=sum(r["realized_slot"]=="True" for r in rows),
            request=sum(bool(r["first_request"]) for r in rows), centered=sum(bool(r["centered"]) for r in rows),
            terminal_slot=sum(r["mode"]==mode and float(r["rear_dx"])>=8.-1e-6 and
                (not r["front_dx"] or float(r["front_dx"])>=8.-1e-6) for r in final_frame),
            collisions=sum(int(r["collisions"]) for r in rows), teleports=sum(int(r["teleports"]) for r in rows))
        if mode != "safety_only":
            col = "feasible" if mode=="active" else "terminal_feasible"
            result["main"][mode]["measured_slot_matrix"] = tally(rows,lambda r:r[col]=="True","realized_slot")
            result["main"][mode]["confirmed_center_matrix"] = tally(rows,lambda r:r[col]=="True","physical_merge")
    for mode in ("safety_only","early","latest"):
        all_rows = [r for r in road if r["mode"]==mode]
        rows = [r for r in all_rows if r["status"]=="observed"]
        result["deadline"][mode] = dict(attempted=len(all_rows), observed=len(rows),
            ahead_before_end=sum(r["ahead_merge_before_end"]=="True" for r in rows),
            ahead_by_nominal=sum(r["attained_by_nominal_time"]=="True" for r in rows),
            eventual_centered=sum(bool(r["centered"]) for r in rows),
            insertion_unconfirmed=len(all_rows)-len(rows),
            collisions=sum(int(r["collisions"]) for r in rows), teleports=sum(int(r["teleports"]) for r in rows))
        if mode!="safety_only":
            result["deadline"][mode]["ahead_before_end_matrix"] = tally(rows,lambda r:int(r["count"])>0,"ahead_merge_before_end")
    result["pulse"] = dict(n=len(pulse), centered=sum(r["physical_merge"]=="True" for r in pulse),
        collisions=sum(int(r["collisions"]) for r in pulse), teleports=sum(int(r["teleports"]) for r in pulse))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
