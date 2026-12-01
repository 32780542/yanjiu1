"""Use the existing from-zero replay scheduler with the preregistered hard stratum."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

HARD=Path(__file__).resolve().parent
sys.path.insert(0,str(HARD.parent))
import suite as base
from hard_physics import run,WINDOWS

REGISTERED=json.loads((HARD/'protocol.json').read_bytes())
ROOT=base.long.short.runtime.ROOT
BASE_FILES=(HARD.parent/'protocol.json',HARD.parent/'suite.py',HARD.parent/'physics.py',HARD.parents[1]/'local_gap.py',
            HARD.parents[1]/'open_flow_reception/observe.py')


def fingerprints():
    sources=base.long.fingerprints()
    for path in (*BASE_FILES,HARD/'protocol.json',HARD/'hard_physics.py',HARD/'suite.py'):
        sources[str(path.relative_to(ROOT))]=hashlib.sha256(path.read_bytes()).hexdigest()
    return sources


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    parser.add_argument('--worker',nargs=2,type=int)
    parser.add_argument('--anchor',type=int)
    args=parser.parse_args()
    with patch.multiple(base,HERE=HARD,run=run,WINDOWS=WINDOWS,REGISTERED=REGISTERED,fingerprints=fingerprints):
        if args.worker:
            base.worker(args.root.resolve(),*args.worker,args.anchor)
        else:
            os.environ['OPENBLAS_NUM_THREADS']='1'
            os.environ['OMP_NUM_THREADS']='1'
            base.suite(args.root.resolve())
