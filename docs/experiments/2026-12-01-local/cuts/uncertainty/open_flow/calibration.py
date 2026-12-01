"""Verify the earlier held pair without counting it in the 24 evaluation runs."""
import argparse
import ast
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from study import HERE,json_file,long_runs
from tables import read


def compare(first,second,final,output):
    roots=[first,second,final]
    data={'manifests':[json.loads((root/'frozen.json').read_bytes()) for root in roots]}
    module=HERE.parent/'middle_lane.py'
    repo=long_runs.short.runtime.ROOT
    rel=module.relative_to(repo)
    fns=[]
    for commit,manifest in zip(('f9c7193','4be0ccd'),data['manifests']):
        source=subprocess.check_output(['git','show',commit+':'+rel.as_posix()],cwd=repo)
        assert sha256(source).hexdigest()==manifest['sources'][str(rel)]
        tree=ast.parse(source)
        fns.append({n.name:sha256(ast.get_source_segment(source.decode(),n).encode()).hexdigest()
                    for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('possible','common')})
    assert fns[0]==fns[1]
    data['identical_math_function_hashes']=fns[0]
    data['replayed_pairs']=[]
    for flow in (1500,1750):
        name=long_runs.short.name(flow,120201,'geometry')
        cases=[r/'cases'/name for r in roots]
        records=[read(d/'observations.csv.gz') for d in cases]
        cols=sorted(records[0][0])
        sha=[]
        for rows in records:
            projected=[[r.get(k,'') for k in cols] for r in rows]
            sha.append(sha256(json.dumps(projected,separators=(',',':')).encode()).hexdigest())
        assert len(set(sha))==1
        rep=[sha256(gzip.decompress((d/'frames.jsonl.gz').read_bytes())).hexdigest() for d in cases]
        assert len(set(rep))==1
        data['replayed_pairs'].append(dict(flow=flow,seed=120201,observations=len(records[0]),
                  projected_columns=cols,identical_common_columns_sha=sha[0],identical_frame_sha=rep[0]))
    json_file(output,data)
    print('Both physical tapes match across three recordings: existing columns, representative frames and formula sources.')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('first','second','final','output'): p.add_argument(k,type=Path)
    a=p.parse_args()
    compare(a.first,a.second,a.final,a.output)
