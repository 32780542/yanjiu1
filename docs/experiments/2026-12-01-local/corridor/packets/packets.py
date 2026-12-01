"""Six naturally departing cohorts. Demand labels are available only to the evaluator."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from itertools import product
import json
from pathlib import Path
from random import Random
import subprocess
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import run as corridor

SPACINGS=(1.8,4.,9.)
SEEDS=(131,172,219)
MODES=('baseline','geometry')


def demand(spacing,seed):
    rng=Random(seed)
    identifiers=[f'v{i:02}' for i in range(36)]
    rng.shuffle(identifiers)
    tape=[]
    labels={}
    for cohort in range(6):
        for layer in range(2):
            for lane in range(3):
                k=identifiers.pop()
                depart=round(cohort*spacing+layer+.5*(lane==1)+rng.choice((0.,.1)),1)
                tape.append(dict(vehicle_id=k,lane=lane,x=8.,requested_s=depart,
                                 speed=round(rng.uniform(27.3,28.3),4)))
                labels[k]=cohort
    return sorted(tape,key=lambda row:(row['requested_s'],row['lane'])),labels


class RoadRecorder(corridor.Recorder):
    def __init__(self,ids,starts_at_preview=False):
        # Sentinel count bypasses the fixed-cohort oracle. Retain all physical
        # crossings, connector checks and continuous coordinates frame by frame.
        super().__init__(list(ids)+['unused-evaluator-sentinel'])


def simulate(spacing,seed,mode,out):
    tape,tags=demand(spacing,seed)
    corridor.demand=lambda case,number:tape
    corridor.Recorder=RoadRecorder
    corridor.run(mode,'packets',seed,out,max_time=205)
    (out/'tags.json').write_text(json.dumps(tags,indent=2),encoding='utf8')


def name(spacing,seed,mode):
    return f'd{spacing:g}_s{seed}_{mode}'


def job(args):
    spacing,seed,mode,root=args
    out=root/name(spacing,seed,mode)
    result=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),str(out),'--one',
                           str(spacing),str(seed),mode],capture_output=True,text=True,timeout=250)
    if result.returncode:
        raise RuntimeError(out.name+' '+result.stderr[-2000:])
    print(out.name,flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--one',nargs=3)
    p.add_argument('--workers',type=int,default=3)
    args=p.parse_args()
    if args.one:
        spacing,seed,mode=args.one
        simulate(float(spacing),int(seed),mode,args.out)
    else:
        args.out.mkdir(parents=True,exist_ok=False)
        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(job,[(*j,args.out) for j in product(SPACINGS,SEEDS,MODES)]))
