"""Paired evidence, fresh output directory per run. See README for denominators."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from itertools import product
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent

CASES = ('222','006','321','late006','late222')
MODES = ('baseline','matched','geometry','geometry_gap')
SEEDS = (6,20,41)


def one(item):
    dest,case,seed,mode = item
    subprocess.run([sys.executable,'-B',str(HERE/'run.py'),'--mode',mode,'--case',case,
                    '--seed',str(seed),'--out',str(dest/f'{case}_{seed}_{mode}')],check=True,timeout=100)


def summarize(dest):
    records = []
    for path in sorted(dest.glob('*/result.json')):
        d = json.loads(path.read_text())
        for stage,p in d['phases'].items():
            q = {'form':'upstream','contract':'middle','expand':'expanded'}[stage]
            snap = d['snapshots'][q]
            g = snap['geometry']
            records.append(dict(case=d['case'],seed=d['seed'],mode=d['mode'],stage=stage,
                input_sha256=d['input_sha256'],entered=len(d['entered']),arrived=len(d['arrived']),
                all_entered_first_tick=int(set(d['entered'].values())=={.1}),
                connectors=len(d['connectors']),collision_count=len(d['collisions']),teleports=len(d['teleports']),
                counts='/'.join(map(str,g['counts'])),occupancy_met=int(g['counts']==g['target']),
                fit_max_m=g['fit_max_error_m'],speed_range_mps=g['speed_range_mps'],
                stable=int(snap['preceding_good_seconds']>=1 and g['instant_good']),
                first_1s_start=d['first_1s_shape'].get(stage),
                window_good_s=round(snap['preceding_good_seconds'],1),
                **{k:v for k,v in p.items() if k!='by_car'},
                by_car='/'.join(str(v) for v in p['by_car'].values())))
    with (dest/'stages.csv').open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(records[0]))
        w.writeheader()
        w.writerows(records)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--workers',type=int,default=2)
    args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    jobs = [(args.out,*j) for j in product(CASES,SEEDS,MODES)]
    with ThreadPoolExecutor(args.workers) as pool:
        list(pool.map(one,jobs))
    summarize(args.out)
