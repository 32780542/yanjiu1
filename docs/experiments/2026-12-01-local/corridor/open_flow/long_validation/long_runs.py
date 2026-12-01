"""600 s independent tapes. A completed, audited four-policy group precedes the next."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import evaluate
import simulate as short

SEEDS=tuple(range(120201,120209))
MODES=short.MODES
FLOWS=short.FLOWS
ZONE=timezone(timedelta(hours=8))
DEADLINE=datetime(2026,12,1,17,30,tzinfo=ZONE)
DURATION,HORIZON=600,1000


def stamp():
    return datetime.now(ZONE).isoformat(timespec='seconds')


def write_json(path,data):
    temp=path.with_name(path.name+'.new')
    temp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    os.replace(temp,path)


def fingerprints():
    files=(HERE/'protocol.md',HERE/'long_runs.py',HERE.parent/'evaluate.py')
    return {**short.sources(),**{str(p.relative_to(short.runtime.ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                                for p in files}}


def excerpt(run_dir,output,start,end):
    with gzip.open(run_dir/'samples.csv.gz','rt') as src,gzip.open(output,'wt',encoding='utf8') as out:
        out.write(next(src))
        for line in src:
            t=float(line.split(',',1)[0])
            if t>end:
                break
            if t>=start:
                out.write(line)


def physical(flow,seed,mode,out):
    runtime=short.runtime
    tape=runtime.n.arrival_tape(seed,flow,DURATION,lanes=3)
    runtime.demand=lambda case,s:tape
    runtime.Recorder=short.OpenRecorder
    if mode in ('cropped','visible_slots'):
        runtime.matched=short.cropped if mode=='cropped' else short.visible
    runtime.run(mode,'steady_arrivals_600',seed,out,max_time=HORIZON)


def worker(root,flow,seed,mode):
    key=short.name(flow,seed,mode)
    final=root/'cases'/key
    if (final/'case.json').exists():
        return
    began=time.monotonic()
    with tempfile.TemporaryDirectory(dir=root/'work',prefix=key+'_') as temp:
        directory=Path(temp)
        run_dir=directory/'physics'
        physical(flow,seed,mode,run_dir)
        status,cohorts,windows,cars=evaluate.summarize_case(run_dir,flow,seed,mode)
        raw=json.loads((run_dir/'result.json').read_bytes())
        status.update(sumo_version=raw['version'],paired_group=f'{flow}/{seed}',elapsed_s=round(time.monotonic()-began,1),
                      stop_reason='collision' if raw['collisions'] else 'teleport' if raw['teleports']
                      else 'drained' if status['requested']==status['arrived'] else 'horizon',
                      collision_events=raw['collisions'],teleport_events=raw['teleports'])
        # No full traffic trajectories are copied to the checkpoint.
        stage=directory/'summary'
        stage.mkdir()
        evaluate.write(stage/'cohorts.csv.gz',cohorts)
        evaluate.write(stage/'vehicles.csv.gz',cars)
        evaluate.write(stage/'natural_good.csv.gz',[w for w in windows if w['stable']])
        if seed==120201 and flow==1750 and mode in ('baseline','visible_slots'):
            excerpt(run_dir,stage/'observed_299_330.csv.gz',299.,330.)
        if raw['collisions'] or raw['teleports']:
            excerpt(run_dir,stage/'stopped_last_5s.csv.gz',max(0.,status['stop_s']-5.),status['stop_s'])
        write_json(stage/'case.json',status)
        os.replace(stage,final)


def invoke(root,flow,seed,mode):
    name=short.name(flow,seed,mode)
    for attempt in range(2):
        if (root/'cases'/name/'case.json').exists():
            return
        log=root/'logs'/(name+f'_{attempt}_{time.time_ns()}.log')
        with log.open('w',encoding='utf8') as f:
            result=subprocess.run([sys.executable,'-B',str(Path(__file__).resolve()),str(root),
                                   '--worker',str(flow),str(seed),mode],stdout=f,stderr=subprocess.STDOUT,timeout=2400)
        if result.returncode==0:
            return
    raise RuntimeError(f'{name}: technical failure after two attempts, see {log}')


def suite(root):
    root.mkdir(parents=True,exist_ok=True)
    for sub in ('work','cases','logs'):
        (root/sub).mkdir(exist_ok=True)
    manifest=root/'frozen.json'
    sources=fingerprints()
    if manifest.exists():
        assert json.loads(manifest.read_bytes())['sources']==sources
    else:
        write_json(manifest,dict(registered=stamp(),seeds=SEEDS,flows=FLOWS,modes=MODES,
                                 duration_s=DURATION,horizon_s=HORIZON,deadline=DEADLINE.isoformat(),sources=sources))
    completed=[]
    for seed in SEEDS:
        for flow in FLOWS:
            names=[short.name(flow,seed,m) for m in MODES]
            done=all((root/'cases'/n/'case.json').exists() for n in names)
            if not done and datetime.now(ZONE)>=DEADLINE:
                write_json(root/'progress.json',dict(status='deadline',completed=completed,now=stamp()))
                return
            if not done:
                assert fingerprints()==sources
                write_json(root/'progress.json',dict(status='running',completed=completed,
                           current=dict(seed=seed,flow=flow,started=stamp()),now=stamp()))
                with ThreadPoolExecutor(len(MODES)) as pool:
                    futures=[pool.submit(invoke,root,flow,seed,m) for m in MODES]
                    for future in futures:
                        future.result()
            rows=[json.loads((root/'cases'/n/'case.json').read_bytes()) for n in names]
            assert len({r['hash'] for r in rows})==1
            completed.append(dict(seed=seed,flow=flow,cases=len(rows),requested_each=rows[0]['requested'],
                                  stops=[r['stop_reason'] for r in rows],finished=stamp()))
            print('paired group',len(completed),seed,flow,stamp(),flush=True)
    assert fingerprints()==sources
    write_json(root/'progress.json',dict(status='complete',completed=completed,now=stamp()))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('--worker',nargs=3)
    args=p.parse_args()
    if args.worker:
        flow,seed,mode=args.worker
        worker(args.out,int(flow),int(seed),mode)
    else:
        suite(args.out)
