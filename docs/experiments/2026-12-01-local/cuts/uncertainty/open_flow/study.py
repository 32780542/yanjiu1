"""Replay the frozen geometry controller and release each full trace after matching it."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime,timedelta,timezone
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
from observation import HERE,process

LONG=HERE.parents[2]/'corridor/open_flow/long_validation'
sys.path.insert(0,str(LONG))
import long_runs
from evaluate import write

ZONE=timezone(timedelta(hours=8))
DEADLINE=datetime(2026,12,1,17,30,tzinfo=ZONE)
SEEDS=tuple(range(120201,120209))
FLOWS=(1500,1750,2000)
ARCHIVE=LONG/'data/evidence.zip'


def now():
    return datetime.now(ZONE).isoformat(timespec='seconds')


def json_file(path,data):
    temp=path.with_suffix('.writing')
    temp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    os.replace(temp,path)


def hashes():
    files=[HERE/'protocol.md',HERE/'recording_note.md',HERE/'study.py',HERE/'observation.py',HERE.parent/'middle_lane.py',LONG/'data/frozen.json',ARCHIVE]
    return {str(p.relative_to(long_runs.short.runtime.ROOT)):sha256(p.read_bytes()).hexdigest() for p in files}


def one(root,seed,flow):
    name=long_runs.short.name(flow,seed,'geometry')
    dst=root/'cases'/name
    if dst.exists():
        return json.loads((dst/'compatibility.json').read_bytes())
    with tempfile.TemporaryDirectory(dir=root/'work',prefix=name+'_') as temp:
        folder=Path(temp)
        long_runs.physical(flow,seed,'geometry',folder/'physics')
        rows,reps,status=process(folder/'physics',flow,seed,ARCHIVE,name)
        summary=folder/'summary'
        summary.mkdir()
        write(summary/'observations.csv.gz',rows)
        with gzip.open(summary/'frames.jsonl.gz','wt',encoding='utf8') as f:
            for frame in reps:
                f.write(json.dumps(frame,separators=(',',':'))+'\n')
        json_file(summary/'compatibility.json',status)
        os.replace(summary,dst)
    return status


def suite(root):
    root=root.resolve()
    for s in ('cases','work'):
        (root/s).mkdir(parents=True,exist_ok=True)
    fp=hashes()
    old=json.loads((LONG/'data/frozen.json').read_bytes())
    assert old['sources']==long_runs.fingerprints()
    manifest=root/'frozen.json'
    if manifest.exists():
        assert json.loads(manifest.read_bytes())['sources']==fp
    else:
        json_file(manifest,dict(registered=now(),seeds=SEEDS,flows=FLOWS,mode='geometry',deadline=DEADLINE.isoformat(),sources=fp))
    schedule=[(seed,flow) for seed in SEEDS for flow in FLOWS]
    results=[]
    with ProcessPoolExecutor(2) as pool:
        for start in range(0,len(schedule),2):
            batch=schedule[start:start+2]
            if datetime.now(ZONE)>=DEADLINE and any(not (root/'cases'/long_runs.short.name(f,s,'geometry')).exists() for s,f in batch):
                break
            assert hashes()==fp and old['sources']==long_runs.fingerprints()
            json_file(root/'progress.json',dict(started=batch,complete=results,now=now()))
            active=[pool.submit(one,root,s,f) for s,f in batch]
            for future in active:
                results.append(future.result())
            print('complete',len(results),'of',len(schedule),now(),flush=True)
    json_file(root/'progress.json',dict(status='complete' if len(results)==len(schedule) else 'cutoff',complete=results,now=now()))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    p.add_argument('--one',nargs=2,type=int,metavar=('SEED','FLOW'))
    args=p.parse_args()
    if args.one:
        for part in ('cases','work'):
            (args.directory/part).mkdir(parents=True,exist_ok=True)
        print(one(args.directory,*args.one))
    else:
        suite(args.directory)
