"""Physical open-flow runs. The controllers receive no cohort labels."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
import hashlib
from itertools import product
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
CORRIDOR=HERE.parent
sys.path[:0]=[str(CORRIDOR),str(CORRIDOR/'cropped'),str(CORRIDOR/'visible_slots')]
import run as runtime
from crop_policy import decide as cropped
from visible_policy import decide as visible

FLOWS=(1500,1750,2000)
SEEDS=(120127,120143)
MODES=('baseline','geometry','cropped','visible_slots')
DURATION=120
HORIZON=420


class OpenRecorder(runtime.Recorder):
    """Keep physical events. There is no fixed all-traffic formation target."""
    def __init__(self,*_):
        super().__init__(())

    def tick(self,t,cars):
        if cars:
            super().tick(t,cars)
        else:
            self.previous={}


def simulate(flow,seed,mode,out):
    tape=runtime.n.arrival_tape(seed,flow,DURATION,lanes=3)
    runtime.demand=lambda case,s:tape
    runtime.Recorder=OpenRecorder
    if mode in ('cropped','visible_slots'):
        runtime.matched=cropped if mode=='cropped' else visible
    runtime.run(mode,'steady_arrivals',seed,out,max_time=HORIZON)


def sources():
    files=[HERE/'simulate.py',HERE/'protocol.md',*(CORRIDOR/n for n in
        ('run.py','road.py','measure.py','policy.py','cropped/crop_policy.py','visible_slots/visible_policy.py')),
        CORRIDOR.parent/'cuts/lane_assignment.py',Path(runtime.n.__file__),Path(runtime.rules.__file__)]
    return {str(f.relative_to(runtime.ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def name(flow,seed,mode):
    return f'f{flow}_s{seed}_{mode}'


def job(args):
    flow,seed,mode,root=args
    target=root/name(flow,seed,mode)
    p=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),str(target),'--one',
                      str(flow),str(seed),mode],capture_output=True,text=True,timeout=2200)
    if p.returncode:
        raise RuntimeError(target.name+' '+p.stderr[-1800:])
    d=json.loads((target/'result.json').read_bytes())
    print(target.name,d['stop_s'],len(d['arrived']),len(d['collisions']),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--one',nargs=3)
    p.add_argument('--workers',type=int,default=4)
    args=p.parse_args()
    if args.one:
        flow,seed,mode=args.one
        simulate(int(flow),int(seed),mode,args.out)
    else:
        args.out.mkdir(parents=True,exist_ok=False)
        frozen=dict(registered_utc=datetime.now(timezone.utc).isoformat(),flow=FLOWS,seeds=SEEDS,
                    modes=MODES,demand_s=DURATION,horizon_s=HORIZON,sources=sources())
        (args.out/'frozen.json').write_text(json.dumps(frozen,indent=2),encoding='utf8')
        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(job,[(*j,args.out) for j in product(FLOWS,SEEDS,MODES)]))
        assert frozen['sources']==sources()
