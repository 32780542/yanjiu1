"""Replay matched geometry_gap traffic and label solver inputs after the physical run."""
import argparse
from collections import Counter,defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
from datetime import datetime
import gzip
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from predict import hooks

HERE=Path(__file__).resolve().parent
OLD=HERE.parent/'open_flow_reception'
LONG=HERE.parents[1]/'corridor/open_flow/long_validation'
sys.path.insert(0,str(LONG))
import long_runs as long
import local_gap,policy
from aggregate import read
from evaluate import write

spec=importlib.util.spec_from_file_location('frozen_reception_labels',OLD/'observe.py')
old_obs=importlib.util.module_from_spec(spec)
spec.loader.exec_module(old_obs)
MOD='geometry_gap'
DEADLINE=datetime(2026,12,1,17,25,tzinfo=long.ZONE)
SEEDS=tuple(range(120201,120209))
FLOWS=(1500,1750,2000)


def sources():
    files=[HERE/n for n in ('study.py','predict.py','protocol.md')]+[OLD/'observe.py',HERE.parent/'local_gap.py',
          OLD/'checkpoint/frozen.json',OLD/'checkpoint/progress.json']
    return {**long.fingerprints(),**{str(f.relative_to(long.short.runtime.ROOT)):sha256(f.read_bytes()).hexdigest() for f in files}}


def representatives(seed,events):
    selected={}
    if seed==SEEDS[0]:
        for i,r in enumerate(events):
            selected.setdefault((r['prediction'],r['initial_dx']<8),i)
    return list(selected.values())


def scan_trace(path,selected,clip):
    wanted={t for e in selected for t in range(round(10*e['t']),round(10*e['t'])+61)}
    previous={};moves=defaultdict(list);n=0
    with gzip.open(path,'rt',newline='') as src,gzip.open(clip,'wt',encoding='utf8',newline='') as sample:
        rd=csv.reader(src);header=next(rd)
        wr=csv.writer(sample);wr.writerow(header)
        for row in rd:
            t=round(10*float(row[0]));vid=row[1];x=float(row[3]);y=float(row[4]);n+=1
            lane=int(row[5]);z=y/3.3;prev=previous.get(vid,lane)
            phys=prev if abs(z-round(z))<=1e-6 else int(z//1)
            if phys!=prev:
                s='up' if x<1250 else 'neck' if x<2050 else 'out' if x<3120 else 'after'
                moves[vid].append((t,s,prev,phys))
            previous[vid]=phys
            if t in wanted: wr.writerow(row)
    return n,moves


def compare(native,old,raw,starts,moves,frames):
    reference=json.loads((old/'case.json').read_bytes())
    assert raw['input_sha256']==reference['hash'] and raw['stop_s']==reference['stop_s']
    assert reference['collision']==len(raw['collisions']) and reference['teleports']==len(raw['teleports'])
    archived=read(old/'receptions.csv.gz')
    known=sorted((float(r['t']),r['e'],r['r'],float(r['brake']),float(r['initial_dx'])) for r in archived)
    assert sorted(starts)==known and raw['action_ticks'].get('gap_start',0)==len(starts)
    physical=sorted((t,k,a,b) for k,ev in moves.items() for t,_,a,b in ev)
    assert physical==sorted((round(10*r['t']),r['id'],r['old'],r['new']) for r in raw['crossings'])
    assert len(physical)==reference['all_crossings'] and frames==reference['frames']
    vehicles=read(old/'vehicles.csv.gz')
    for r in vehicles:
        vid=r['id']
        assert raw['entered'].get(vid)==(float(r['entered_s']) if r['entered_s'] else None)
        assert raw['arrived'].get(vid)==(float(r['arrived_s']) if r['arrived_s'] else None)
        for sec in ('up','neck','out','after'):
            ev=[(a,b) for _,s,a,b in moves[vid] if s==sec]
            assert sum(abs(a-b) for a,b in ev)==int(r[sec+'_crossings'])
            assert sum(a==d and b==c for (a,b),(c,d) in zip(ev,ev[1:]))==int(r[sec+'_opposites'])
    assert len(raw['entered'])==reference['entered'] and len(raw['arrived'])==reference['arrived']
    return dict(hash=reference['hash'],requested=len(vehicles),entered=len(raw['entered']),arrived=len(raw['arrived']),
                frames=frames,crossings=len(physical),gap_starts=len(starts),collision=reference['collision'],
                teleport=reference['teleports'],stop_s=reference['stop_s'])


def worker(root,seed,flow):
    name=long.short.name(flow,seed,MOD)
    dst=root/'cases'/name
    if dst.exists(): return json.loads((dst/'case.json').read_bytes())
    with tempfile.TemporaryDirectory(dir=root/'work',prefix=name+'_') as tmp:
        tmp=Path(tmp);native=tmp/'physics';summary=tmp/'summary';summary.mkdir()
        tracks,watch,records,starts,calls=hooks(long.short.runtime,policy,local_gap)
        with patch.object(long.short.runtime.n,'LocalTracks',tracks),patch.object(local_gap,'plan_gap',watch):
            long.physical(flow,seed,MOD,native)
        raw=json.loads((native/'result.json').read_bytes())
        safety={round(a[0]*10) for a in raw['collisions']+raw['teleports']}
        events=old_obs.label(native/'samples.csv.gz',records,safety)
        assert len(events)==len(records)
        chosen=representatives(seed,records)
        for i,row in enumerate(events):
            row.update(seed=seed,flow=flow,representative=int(i in chosen),event=i)
        write(summary/'events.csv.gz',events)
        frames,moves=scan_trace(native/'samples.csv.gz',[records[i] for i in chosen],summary/'selected.csv.gz')
        status=compare(native,OLD/'checkpoint/cases'/name,raw,starts,moves,frames)
        status.update(seed=seed,flow=flow,call_counts=dict(calls),events=len(events),
                      first_calls=sum(r['first_call'] for r in records),first_eligible=sum(r['first_eligible'] for r in records),
                      reps=len(chosen),safety_ticks=sorted(safety))
        long.write_json(summary/'case.json',status)
        os.replace(summary,dst)
    return status


def suite(root):
    for part in ('cases','work'): (root/part).mkdir(parents=True,exist_ok=True)
    root=root.resolve();fp=sources()
    old=json.loads((OLD/'checkpoint/frozen.json').read_bytes())
    assert all(fp[k]==v for k,v in old['sources'].items() if k in fp)
    manifest=root/'frozen.json'
    if manifest.exists():
        assert json.loads(manifest.read_bytes())['sources']==fp
    else:
        long.write_json(manifest,dict(time=long.stamp(),sources=fp,seeds=SEEDS,flows=FLOWS,deadline=DEADLINE.isoformat()))
    schedule=[(s,f) for s in SEEDS for f in FLOWS];done=[]
    with ProcessPoolExecutor(2) as pool:
        for first in range(0,len(schedule),2):
            jobs=schedule[first:first+2]
            if datetime.now(long.ZONE)>=DEADLINE: break
            assert sources()==fp
            long.write_json(root/'progress.json',dict(now=long.stamp(),complete=done,active=jobs))
            jobs=[pool.submit(worker,root,s,f) for s,f in jobs]
            for j in jobs: done.append(j.result())
            print('completed',len(done),'of 24',long.stamp(),flush=True)
    long.write_json(root/'progress.json',dict(now=long.stamp(),complete=done,status='complete' if len(done)==24 else 'cutoff'))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('--one',nargs=2,type=int)
    a=p.parse_args()
    if a.one:
        for s in ('work','cases'): (a.root/s).mkdir(parents=True,exist_ok=True)
        print(worker(a.root,*a.one))
    else: suite(a.root)
