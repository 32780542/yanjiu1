"""One low-concurrency, frozen geometry_gap suite; geometry controls are read-only."""
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from observe import hooks,label

HERE=Path(__file__).resolve().parent
LOCAL=HERE.parents[1]
LONG=LOCAL/"corridor/open_flow/long_validation"
sys.path.insert(0,str(LONG))
import long_runs as long
import policy
from long_runs import short,evaluate


def worker(root,flow,seed):
    key=short.name(flow,seed,"geometry_gap")
    final=root/"cases"/key
    if final.is_dir():
        return
    start=time.monotonic()
    with TemporaryDirectory(dir=root/"work",prefix=key+"_") as tmp:
        temp=Path(tmp)
        stage=temp/"summary"
        stage.mkdir()
        native=temp/"physics"
        tracks,observe,calls,starts=hooks(short.runtime,policy)
        with patch.object(short.runtime.n,"LocalTracks",tracks),patch.object(policy,"receiving_speed",observe):
            long.physical(flow,seed,"geometry_gap",native)
        raw=json.loads((native/"result.json").read_bytes())
        assert raw["action_ticks"].get("gap_start",0)==len(starts)==calls.get("gap_start",0)
        safety={round(a[0]*10) for a in raw["collisions"]+raw["teleports"]}
        events=label(native/"samples.csv.gz",starts,safety)
        evaluate.write(stage/"receptions.csv.gz",events)
        # Official evaluation also reconstructs and cross-checks every native crossing.
        status,cohorts,windows,cars=evaluate.summarize_case(native,flow,seed,"geometry_gap")
        status.update(sumo_version=raw["version"],paired_group=f"{flow}/{seed}",
                      stop_reason="collision" if raw["collisions"] else "teleport" if raw["teleports"] else
                         "drained" if status["requested"]==status["arrived"] else "horizon",
                      collision_events=raw["collisions"],teleport_events=raw["teleports"],elapsed_s=round(time.monotonic()-start,2))
        evaluate.write(stage/"cohorts.csv.gz",cohorts)
        evaluate.write(stage/"vehicles.csv.gz",cars)
        evaluate.write(stage/"natural_good.csv.gz",[w for w in windows if w["stable"]])
        long.write_json(stage/"case.json",status)
        long.write_json(stage/"trigger_counts.json",dict(calls=dict(calls),outcomes=dict(Counter(e["outcome"] for e in events)),
            first_command_lower=sum(e["lowers_first_command"] for e in events)))
        if safety:
            long.excerpt(native,stage/"stopped_last_5s.csv.gz",max(0.,status["stop_s"]-5),status["stop_s"])
        os.replace(stage,final)


def fingerprints():
    p=[HERE/"protocol.json",HERE/"observe.py",HERE/"run.py",LOCAL/"gap/local_gap.py"]
    return {**long.fingerprints(),**{str(s.relative_to(short.runtime.ROOT)):hashlib.sha256(s.read_bytes()).hexdigest() for s in p}}


def suite(root):
    for sub in ("work","cases","logs"):
        (root/sub).mkdir(parents=True,exist_ok=True)
    frozen=root/"frozen.json"
    sig=fingerprints()
    if frozen.exists():
        assert json.loads(frozen.read_bytes())["sources"]==sig
    else:
        long.write_json(frozen,dict(registered=long.stamp(),sources=sig,
            deadline=long.DEADLINE.isoformat(),flow=long.FLOWS,seed=long.SEEDS,workers=1))
    completed=[]
    for seed in long.SEEDS:
        for flow in long.FLOWS:
            case=short.name(flow,seed,"geometry_gap")
            ready=root/"cases"/case/"case.json"
            if not ready.exists() and datetime.now(long.ZONE)>=long.DEADLINE:
                long.write_json(root/"progress.json",dict(status="deadline",completed=completed,now=long.stamp()))
                return
            if not ready.exists():
                assert fingerprints()==sig
                long.write_json(root/"progress.json",dict(status="running",completed=completed,current=case,now=long.stamp()))
                for attempt in range(2):
                    with (root/"logs"/f"{case}_{time.time_ns()}.log").open("w",encoding="utf8") as f:
                        out=subprocess.run([sys.executable,"-B",str(HERE/"run.py"),str(root),"--worker",str(flow),str(seed)],
                            stdout=f,stderr=subprocess.STDOUT,timeout=3600)
                    if out.returncode==0:
                        break
                if not ready.exists():
                    raise RuntimeError(case+" incomplete after retry")
            completed.append(dict(seed=seed,flow=flow,finished=long.stamp()))
            print(case,long.stamp(),flush=True)
    assert fingerprints()==sig
    long.write_json(root/"progress.json",dict(status="complete",completed=completed,now=long.stamp()))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("--worker",nargs=2,type=int)
    args=p.parse_args()
    if args.worker:
        worker(args.root.resolve(),*args.worker)
    else:
        os.environ["OPENBLAS_NUM_THREADS"]="1"
        os.environ["OMP_NUM_THREADS"]="1"
        suite(args.root.resolve())
