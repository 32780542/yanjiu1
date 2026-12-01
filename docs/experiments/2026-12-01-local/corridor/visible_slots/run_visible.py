"""Frozen 32-tape negative-observation comparison with temporary full trajectories."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
import gzip
from io import StringIO
from itertools import groupby,product
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile,ZIP_DEFLATED

HERE=Path(__file__).resolve().parent
CROPPED=HERE.parent/'cropped'
sys.path.insert(0,str(CROPPED))
from experiment import corridor,initial
from audit_holdout import audit
from visible_policy import decide


def single(n,spacing,seed,out,input_path=None):
    tape=json.loads(input_path.read_bytes()) if input_path else initial(n,spacing,seed)
    corridor.demand=lambda case,number:tape
    corridor.matched=decide
    return corridor.run('visible_slots','holdout',seed,out)


def worker(n,spacing,seed,root):
    case=f'n{n}_d{spacing}_s{seed}'
    with tempfile.TemporaryDirectory(prefix='visible_') as box:
        out=Path(box)/'run'
        single(n,spacing,seed,out)
        start,frames,moves=audit(out)
        with ZipFile(CROPPED/'data'/'cropped.zip') as z:
            p=case+'_cropped/'
            old=json.loads(z.read(p+'result.json'))
            stream=StringIO(gzip.decompress(z.read(p+'samples.csv.gz')).decode())
            _,rows=next(groupby(csv.DictReader(stream),key=lambda row:row['t']))
            old_start=tuple(sorted(tuple(r[f] for f in ('id','edge','x','y','lane','speed')) for r in rows))
        new=json.loads((out/'result.json').read_bytes())
        assert start==old_start and new['input_sha256']==old['input_sha256']
        records=[]
        for label,data in [('cropped',old),('visible_slots',new)]:
            for stage,point in [('form','upstream'),('contract','middle'),('expand','expanded')]:
                state=data['snapshots'].get(point,{})
                g=state.get('geometry',{})
                rec=data['phases'].get(stage,{})
                records.append(dict(n=n,spacing=spacing,seed=seed,mode=label,stage=stage,
                    hash=data['input_sha256'],same_first_frame=1,entered=len(data['entered']),
                    arrived=len(data['arrived']),collision=len(data['collisions']),teleport=len(data['teleports']),
                    stable=int(state.get('preceding_good_seconds',0)>=1 and g.get('instant_good',False)),
                    ever=int(stage in data['first_1s_shape']),counts='/'.join(map(str,g.get('counts',()))),
                    target_met=int(bool(g) and g['counts']==g['target']),fit_max_m=g.get('fit_max_error_m'),
                    actual=rec.get('actual'),minimum=rec.get('required_min'),max_ind=rec.get('actual_max'),
                    repeaters=rec.get('actual_repeaters'),excess_if_target_met=rec.get('excess_if_target_met'),
                    attained_min=rec.get('attained_min'),realized_excess=rec.get('realized_endpoint_excess')))
        if seed==120101 and (spacing==24 or n==24):
            with ZipFile(root/(case+'.zip'),'x',compression=ZIP_DEFLATED) as z:
                for name in ('input.json','result.json','samples.csv.gz','sumo.log'):
                    z.write(out/name,name)
        (root/(case+'.json')).write_text(json.dumps(dict(rows=records,frames=frames,moves=moves)),encoding='utf8')


def job(args):
    n,spacing,seed,root=args
    proc=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),str(root),'--one',
                         str(n),str(spacing),str(seed)],capture_output=True,text=True,timeout=180)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-3000:])
    print(n,spacing,seed,flush=True)


def suite(root,workers):
    root.mkdir(parents=True,exist_ok=False)
    tuples=list(product((18,24),(24,40),range(120101,120109)))
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(job,[(*j,root) for j in tuples]))
    rows=[]
    frames=moves=0
    for file in sorted(root.glob('n*.json')):
        ds=json.loads(file.read_text())
        rows.extend(ds['rows'])
        frames+=ds['frames']
        moves+=ds['moves']
    with (root/'stages.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,rows[0]);w.writeheader();w.writerows(rows)
    print('validated real frames and line crossings',frames,moves,len(rows))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--one',nargs=3,type=int)
    p.add_argument('--input',type=Path)
    p.add_argument('--seed',type=int)
    p.add_argument('--workers',type=int,default=4)
    args=p.parse_args()
    if args.one:
        worker(*args.one,args.out)
    elif args.input:
        if args.seed is None:
            p.error('--input requires --seed')
        single(None,None,args.seed,args.out,input_path=args.input)
    else:
        suite(args.out,args.workers)
