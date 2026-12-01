"""Run all registered paired replays, one native SUMO process at a time."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from physics import HERE,LOCAL,WINDOWS,long,run

REGISTERED=json.loads((HERE/'protocol.json').read_bytes())
LIMIT=datetime(2026,12,1,17,35,tzinfo=long.ZONE)


def fingerprints():
    sources=long.fingerprints()
    for path in (HERE/'protocol.json',HERE/'physics.py',HERE/'suite.py',HERE.parent/'local_gap.py',
                 HERE.parent/'open_flow_reception/observe.py'):
        sources[str(path.relative_to(long.short.runtime.ROOT))]=hashlib.sha256(path.read_bytes()).hexdigest()
    return sources


def worker(root,flow,seed,anchor):
    native_id=f'f{flow}_s{seed}'
    case=root/'cases'/native_id
    case.mkdir(parents=True,exist_ok=True)
    target=None
    if anchor is not None:
        reference=json.loads((case/'treatment/evidence.json').read_bytes())
        original=next(e for e in reference['events'] if e['window']==anchor)
        target={k:original[k] for k in ('window','t','r','e')}
    final=case/(f'cancel_{anchor}' if anchor is not None else 'treatment')
    with TemporaryDirectory(dir=root/'work',prefix=native_id+'_') as tmp:
        staging=Path(tmp)/'evidence'
        staging.mkdir()
        run(flow,seed,staging,Path(tmp)/'native',target)
        os.replace(staging,final)


def suite(root):
    for sub in ('cases','logs','work'):
        (root/sub).mkdir(parents=True,exist_ok=True)
    sig=fingerprints()
    freeze=root/'frozen.json'
    if freeze.exists():
        assert json.loads(freeze.read_bytes())['sources']==sig
    else:
        long.write_json(freeze,dict(registered=long.stamp(),sources=sig,deadline=LIMIT.isoformat(),workers=1))
    assert [list(w) for w in WINDOWS]==REGISTERED['tapes']['windows_s']
    done=[]
    def progress(status,current=None):
        long.write_json(root/'progress.json',dict(status=status,now=long.stamp(),completed=done,current=current))
    for seed in REGISTERED['tapes']['seeds']:
        for flow in REGISTERED['tapes']['flows']:
            case=root/'cases'/f'f{flow}_s{seed}'
            agenda=[None]
            for anchor in agenda:
                arm=f'cancel_{anchor}' if anchor is not None else 'treatment'
                name=f'{case.name}_{arm}'
                out=case/arm/'evidence.json'
                if not out.exists():
                    if datetime.now(long.ZONE)>=LIMIT:
                        progress('deadline')
                        return
                    assert fingerprints()==sig
                    progress('running',name)
                    for i in range(2):
                        with (root/'logs'/f'{name}_{time.time_ns()}.log').open('w',encoding='utf8') as f:
                            args=[sys.executable,'-B',str(HERE/'suite.py'),str(root),'--worker',str(flow),str(seed)]
                            if anchor is not None:
                                args.extend(('--anchor',str(anchor)))
                            proc=subprocess.run(args,stdout=f,stderr=subprocess.STDOUT,timeout=3600)
                        if proc.returncode==0:
                            break
                    if not out.exists():
                        progress('technical_error',name)
                        raise RuntimeError(name)
                data=json.loads(out.read_bytes())
                done.append(name)
                if anchor is None:
                    agenda.extend(e['window'] for e in data['events'])
                print(name,data['stop_s'],len(data['events']),long.stamp(),flush=True)
    assert fingerprints()==sig
    progress('complete')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--worker',nargs=2,type=int)
    parser.add_argument('--anchor',type=int)
    args=parser.parse_args()
    if args.worker:
        worker(args.root.resolve(),*args.worker,args.anchor)
    else:
        os.environ['OPENBLAS_NUM_THREADS']='1'
        os.environ['OMP_NUM_THREADS']='1'
        suite(args.root.resolve())
