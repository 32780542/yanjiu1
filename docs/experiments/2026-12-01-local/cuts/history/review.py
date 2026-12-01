"""Recount physical crossings and stable checkpoints directly from archived XY."""
from collections import defaultdict
import csv
import gzip
from hashlib import sha256
from io import StringIO
import json
from math import floor
from pathlib import Path
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
CORRIDOR = HERE.parent.parent/'corridor'
sys.path.insert(0,str(CORRIDOR))
from audit import shape


def row(data, samples, tape, fits):
    assert sha256(tape).hexdigest()==data['input_sha256']
    ids = sorted(data['entered'])
    assert len(ids)==6
    prev = {}
    events = []
    frames = defaultdict(dict)
    for raw in csv.DictReader(StringIO(gzip.decompress(samples).decode())):
        i,y,t = raw['id'],float(raw['y']),float(raw['t'])
        z = y/3.3
        lane = prev.get(i,int(raw['lane'])) if abs(z-round(z))<1e-6 else floor(z)
        if i in prev and lane!=prev[i]:
            events.append((t,i,prev[i],lane))
        prev[i] = lane
        frames[round(10*t)][i] = dict(edge=raw['edge'],x=float(raw['x']),y=y,
                                      v=float(raw['speed']),idx=lane)
    assert sorted(events)==sorted((e['t'],e['id'],e['old'],e['new']) for e in data['crossings'])
    assert all(m['old_lane']==m['new_lane'] for m in data['connectors'])
    phase_specs=[('contract','middle',2,'neck'),('expand','expanded',3,'out')]
    if not data['case'].startswith('late'):
        phase_specs.insert(0,('form','upstream',3,'up'))
    stable = {}
    for phase, checkpoint, lanes, edge in phase_specs:
        snap = data['snapshots'][checkpoint]
        tick=round(snap['t']*10)
        stable[phase]=all(shape(frames[i],lanes) and all(c['edge']==edge for c in frames[i].values())
                          for i in range(tick-10,tick+1))
        assert stable[phase]==(snap['preceding_good_seconds']>=1 and snap['geometry']['instant_good'])
    final=data['snapshots']['expanded']
    final_time=final['t']
    def score(until):
        counts = dict.fromkeys(ids,0)
        for t,i,a,b in events:
            if t<=until:
                counts[i]+=abs(b-a)
        v = tuple(counts.values())
        return sum(v), max(v), sum(d>=2 for d in v), '/'.join(map(str,v))
    c,b,r,loads=score(final_time)
    ce,be,re,exit_loads=score(float('inf'))
    if data['mode']=='geometry_history_preview':
        assert len(fits)==6
        assert sorted(f['opening']['t'] for f in fits)==sorted(f['t'] for f in data['first_opening'].values())
        assert all(f['opening']['lanes_here']==2 and 0<=f['opening']['distance']<=200 for f in fits)
    return dict(case=data['case'],seed=data['seed'],mode=data['mode'],input_sha256=data['input_sha256'],
                stable=' / '.join(k for k,v in stable.items() if v),all_stable=int(all(stable.values())),
                end_counts='/'.join(map(str,final['geometry']['counts'])),end_error_m=final['geometry']['fit_max_error_m'],
                end_c=c,end_b=b,end_r=r,end_loads=loads,exit_c=ce,exit_b=be,exit_r=re,exit_loads=exit_loads,
                stop_s=data['stop_s'],expansion_first_good=data['first_1s_shape'].get('expand'),
                arrived=len(data['arrived']),collisions=len(data['collisions']),teleports=len(data['teleports']),
                after_end=ce-c,after_first_exit=sum(t>=min(data['arrived'].values()) for t,_,_,_ in events),
                ambiguous=sum(f['ambiguous'] for f in fits),lost=sum(f['forgotten'] for f in fits))


def main():
    records=[]
    def extract(archive, base, split):
        d=json.loads(archive.read(base+'result.json'))
        records.append(dict(split=split,**row(d,archive.read(base+'samples.csv.gz'),
                                              archive.read(base+'input.json'),
                                              json.loads(archive.read(base+'local_fits.json'))
                                              if base+'local_fits.json' in archive.namelist() else [])))
    with ZipFile(CORRIDOR/'data/raw.zip') as z:
        for case in ('222','late222','late006'):
            for seed in (6,20,41):
                extract(z,f'{case}_{seed}_geometry/','dev')
    for folder,split in (('evidence','dev'),('preview_evidence','dev'),('holdout','holdout')):
        for file in sorted((HERE/folder).glob('*.zip')):
            with ZipFile(file) as z:
                assert z.testzip() is None
                extract(z,'',split)
    groups=defaultdict(list)
    by_input=defaultdict(list)
    for r in records:
        groups[r['split'],r['case'],r['mode']].append(r)
        by_input[r['split'],r['case'],r['seed']].append(r)
    assert len(by_input)==18 and len(records)==45
    assert all(len({r['input_sha256'] for r in pair})==1 for pair in by_input.values())
    assert all(len(group)==3 for group in groups.values())
    with (HERE/'results.csv').open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=records[0])
        writer.writeheader()
        writer.writerows(records)
    for key, group in sorted(groups.items()):
        exact=(12,3,5) if key[1]=='late006' else (6,2,1)
        def reached(r,prefix):
            return r['all_stable'] and (r[prefix+'_c'],r[prefix+'_b'],r[prefix+'_r'])==exact
        print(key,'stable',sum(r['all_stable'] for r in group),
              'optimum at checkpoint/exit',sum(reached(r,'end') for r in group),
              sum(reached(r,'exit') for r in group),'end_R',[r['end_r'] for r in group],
              'exit_R',[r['exit_r'] for r in group])


if __name__=='__main__':
    main()
