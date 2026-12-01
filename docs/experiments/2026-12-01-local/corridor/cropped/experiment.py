"""One cropped-window policy, same prospective 18/24-car tapes as holdout.py."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile,ZIP_DEFLATED

HERE=Path(__file__).resolve().parent
sys.path[:0]=[str(HERE.parent),str(HERE.parent.parent)]
import run as corridor
from holdout import initial
from crop_policy import decide

SEEDS=range(120101,120109)


def simulate(n,spacing,seed,folder):
    rows=initial(n,spacing,seed)
    corridor.demand=lambda case,number:rows
    corridor.matched=decide
    corridor.run('cropped','holdout',seed,folder)


def job(args):
    n,spacing,seed,root=args
    folder=root/f'n{n}_d{spacing}_s{seed}_cropped'
    result=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),str(folder),'--one',
                           str(n),str(spacing),str(seed)],capture_output=True,text=True,timeout=200)
    if result.returncode:
        raise RuntimeError(folder.name+' '+result.stderr[-2000:])
    print(folder.name,flush=True)


def summarize(root,out):
    with (HERE.parent.parent/'heldout_cases.csv').open(encoding='utf-8-sig') as f:
        control={(int(r['size']),int(r['spacing_m']),int(r['seed']),r['mode']):r for r in csv.DictReader(f)}
    out.mkdir(parents=True,exist_ok=True)
    records=[]
    with ZipFile(out/'cropped.zip','x',compression=ZIP_DEFLATED) as z:
        for n,spacing,seed in product((18,24),(24,40),SEEDS):
            folder=root/f'n{n}_d{spacing}_s{seed}_cropped'
            for name in ('input.json','result.json','samples.csv.gz','sumo.log'):
                z.write(folder/name,folder.name+'/'+name)
            d=json.loads((folder/'result.json').read_bytes())
            for old in ('baseline','geometry'):
                assert d['input_sha256']==control[n,spacing,seed,old]['input_sha256']
            for stage,point in [('form','upstream'),('contract','middle'),('expand','expanded')]:
                p=d['phases'].get(stage,{})
                g=d['snapshots'].get(point,{})
                geometry=g.get('geometry',{})
                records.append(dict(n=n,spacing=spacing,seed=seed,stage=stage,input_sha256=d['input_sha256'],
                    entrants=len(d['entered']),arrived=len(d['arrived']),collision=len(d['collisions']),teleport=len(d['teleports']),
                    at_tick_one=int(set(d['entered'].values())=={.1}),snapshot=int(bool(g)),
                    counts='/'.join(map(str,geometry.get('counts',()))),
                    stable=int(g.get('preceding_good_seconds',0)>=1 and geometry.get('instant_good',False)),
                    ever=int(stage in d['first_1s_shape']),fit_max_m=geometry.get('fit_max_error_m'),
                    target_met=int(bool(g) and geometry['counts']==geometry['target']),
                    actual=p.get('actual'),target_min=p.get('required_min'),
                    max_ind=p.get('actual_max'),repeaters=p.get('actual_repeaters'),
                    excess_if_target_met=p.get('excess_if_target_met'),
                    **{model+'_'+k:control[n,spacing,seed,model][stage+'_'+k]
                       for model in ('baseline','geometry') for k in ('stable','occupancy','moves','max','repeat')}))
    with (out/'stages.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,records[0]);w.writeheader();w.writerows(records)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--one',nargs=3,type=int)
    p.add_argument('--package',type=Path)
    p.add_argument('--workers',type=int,default=3)
    args=p.parse_args()
    if args.one:
        simulate(*args.one,args.root)
    elif args.package:
        summarize(args.root,args.package)
    else:
        args.root.mkdir(parents=True,exist_ok=False)
        with ThreadPoolExecutor(args.workers) as pool:
            list(pool.map(job,[(*x,args.root) for x in product((18,24),(24,40),SEEDS)]))
