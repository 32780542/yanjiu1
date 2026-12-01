"""Run the frozen cropped-window controller with a new native SUMO departure tape."""
import argparse
import json
from pathlib import Path
from uuid import uuid4
from experiment import corridor,decide


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True,help='JSON list of vehicle_id, lane, x, speed, requested_s')
    p.add_argument('--seed',type=int,required=True)
    p.add_argument('--out',type=Path)
    p.add_argument('--gui',action='store_true')
    p.add_argument('--delay',type=int,default=25)
    p.add_argument('--max-time',type=float,default=160)
    args=p.parse_args()
    rows=json.loads(args.input.read_bytes())
    corridor.demand=lambda case,seed:rows
    corridor.matched=decide
    out=args.out or corridor.ROOT/'tmp'/'corridor'/('cropped_'+uuid4().hex[:10])
    corridor.run('cropped','holdout',args.seed,out,gui=args.gui,delay=args.delay,max_time=args.max_time)
    print(out.resolve())
