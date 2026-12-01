"""Tagged-cohort conditional outcomes and unlabelled surrounding traffic."""
import argparse
from collections import Counter,defaultdict
import csv
import gzip
from io import StringIO
import json
from math import floor
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED

from packets import SPACINGS,SEEDS,MODES,name,HERE
from lane_assignment import solve_lanes
from measure import geometry


def load_frames(raw):
    frames=defaultdict(dict)
    prev={}
    for row in csv.DictReader(StringIO(gzip.decompress(raw).decode())):
        k=row['id']
        y=float(row['y'])
        scaled=y/3.3
        lane=prev.get(k,int(row['lane'])) if abs(scaled-round(scaled))<1e-6 else floor(scaled)
        prev[k]=lane
        frames[round(10*float(row['t']))][k]=dict(x=float(row['x']),y=y,lane=lane,
                                                  v=float(row['speed']),edge=row['edge'])
    return frames


def components(frame):
    clusters=[]
    for k in sorted(frame,key=lambda i:frame[i]['x']):
        if not clusters or frame[k]['x']-frame[clusters[-1][-1]]['x']>50.:
            clusters.append([])
        clusters[-1].append(k)
    return [set(c) for c in clusters]


def neighbors(frame,original):
    own=original.intersection(frame)
    head=max(frame[k]['x'] for k in own)
    tail=min(frame[k]['x'] for k in own)
    inside=sum(tail <= c['x'] <= head for k,c in frame.items() if k not in original)
    clusters=[c for c in components(frame) if own & c]
    attached=set.union(*clusters)-own
    fov_clipped=group_clipped=local_foreign=0
    for k in own:
        x=frame[k]['x']
        observed={i:c for i,c in frame.items() if -100<=c['x']-x<=200}
        group=next(c for c in components(observed) if k in c)
        fov_clipped+=not original.issubset(observed)
        group_clipped+=not original.issubset(group)
        local_foreign+=bool(group-original)
    intact=int(len(own)==6 and not inside and len(clusters)==1)
    return dict(foreign_inside=inside,connected_foreign=len(attached),own_components=len(clusters),
                ego_fov_clipped=fov_clipped,ego_group_clipped=group_clipped,
                ego_with_foreign=local_foreign,original_contiguous=intact)


def snapshot(frames,tick,original,edge,lanes):
    frame=frames[tick]
    cohort={k:v for k,v in frame.items() if k in original}
    in_section=sum(c['edge']==edge for c in cohort.values())
    full=len(cohort)==6 and in_section==6
    info=dict(time_s=tick/10,available=len(cohort),in_section=in_section,full=int(full),**neighbors(frame,original))
    if not full:
        return info,cohort
    individual_geometries=[]
    intact_history=[]
    for i in range(tick-10,tick+1):
        f=frames.get(i,{})
        rows={k:c for k,c in f.items() if k in original}
        agree=len(rows)==6 and all(c['edge']==edge for c in rows.values())
        individual_geometries.append(agree and geometry(rows,lanes)['instant_good'])
        intact_history.append(agree and neighbors(f,original)['original_contiguous'])
    g=geometry(cohort,lanes)
    info.update(counts='/'.join(map(str,g['counts'])),target_met=int(g['counts']==g['target']),
                fit_max_m=g['fit_max_error_m'],shape_1s=int(all(individual_geometries)),
                intact_shape_1s=int(all(individual_geometries) and all(intact_history)))
    return info,cohort


def run_analysis(get,spacing,seed,mode):
    prefix=name(spacing,seed,mode)+'/'
    tags=json.loads(get(prefix+'tags.json'))
    d=json.loads(get(prefix+'result.json'))
    input_rows={r['vehicle_id']:r for r in json.loads(get(prefix+'input.json'))}
    frames=load_frames(get(prefix+'samples.csv.gz'))
    entries={}
    near_min_speed=100.
    small_speeds=0
    min_gap=float('inf')
    overlap_frames=Counter()
    reconstructed=[]
    previous={}
    for i,f in frames.items():
        for k,c in f.items():
            entries.setdefault(k,(i,c))
            if k in previous and previous[k]!=c['lane']:
                reconstructed.append((i/10,k,previous[k],c['lane']))
            previous[k]=c['lane']
            if 1250<=c['x']<=1500:
                near_min_speed=min(near_min_speed,c['v'])
                small_speeds+=c['v']<2.
        ordered=sorted(f.items(),key=lambda pair:pair[1]['x'])
        for j,(rear,r) in enumerate(ordered):
            for front,s in ordered[j+1:]:
                gap=s['x']-r['x']-4
                if gap>max(0,min_gap):
                    break
                if abs(s['y']-r['y'])<1.8:
                    min_gap=min(min_gap,gap)
                    if gap<0:
                        overlap_frames[tuple(sorted((rear,front)))]+=1
    assert sorted(reconstructed)==sorted((e['t'],e['id'],e['old'],e['new']) for e in d['crossings'])
    data=dict(spacing=spacing,seed=seed,mode=mode,input_sha256=d['input_sha256'],
        entered=len(d['entered']),arrived=len(d['arrived']),last_s=d['stop_s'],collisions=len(d['collisions']),
        teleports=len(d['teleports']),connector_crossings=len(d['connectors']),
        true_line_crossings=len(reconstructed),projected_min_overlap_lane_gap_m=round(min_gap,4),
        rectangle_overlap_pair_ticks=sum(overlap_frames.values()),
        min_speed_near_drop=round(near_min_speed,4),below_2mps_vehicle_s=round(small_speeds*.1,1))
    rows=[]
    for label in range(6):
        ids={k for k,v in tags.items() if v==label}
        previous_time=0.
        src={k:entries[k][1] for k in ids if k in entries}
        for stage,trigger,edge,lanes in [('form',1245,'up',3),('contract',2045,'neck',2),('expand',3120,'out',3)]:
            record=dict(spacing=spacing,seed=seed,mode=mode,cohort=label,stage=stage)
            tick=next((i for i,f in frames.items() if any(k in f and f[k]['x']>=trigger for k in ids)),None)
            if tick is None:
                rows.append(dict(record,full=0,reason='not_reached'))
                src={}
                continue
            snap,cohort=snapshot(frames,tick,ids,edge,lanes)
            record.update(snap)
            if len(src)==6 and snap['full']:
                source=[src[k]['lane'] for k in sorted(ids)]
                target=(2,2,2) if lanes==3 else (3,3,0)
                bound=solve_lanes(source,target)
                counts=dict.fromkeys(sorted(ids),0)
                for t,k,old,new in reconstructed:
                    if k in ids and previous_time<t<=tick/10:
                        counts[k]+=abs(new-old)
                actual=sum(counts.values())
                attained=tuple(map(int,snap['counts'].split('/')))
                realized=solve_lanes(source,attained)
                record.update(actual=actual,actual_max=max(counts.values()),
                    repeaters=sum(v>=2 for v in counts.values()),conditional_min=bound.total,
                    conditional_min_max=bound.maximum,conditional_min_repeaters=bound.repeaters,
                    excess_if_target_met=actual-bound.total if snap['target_met'] else None,
                    attained_endpoint_excess=actual-realized.total,
                    by_id=json.dumps(counts,separators=(',',':')))
            previous_time=tick/10
            src=cohort if snap['full'] else {}
            rows.append(record)
    entry_rows=[]
    for k,row in input_rows.items():
        t,c=entries[k] if k in entries else (None,{})
        entry_rows.append(dict(spacing=spacing,seed=seed,mode=mode,id=k,cohort=tags[k],
            scheduled=row['requested_s'],entered_frame_s=t/10 if t is not None else None,
            x=c.get('x'),lane=c.get('lane'),speed=c.get('v')))
    return data,rows,entry_rows


def write(path,rows):
    with path.open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,dict.fromkeys(k for r in rows for k in r))
        w.writeheader()
        w.writerows(rows)


def main(source,out):
    out.mkdir(exist_ok=True,parents=True)
    if source.is_dir():
        def get(key):
            return (source/key).read_bytes()
    else:
        z=ZipFile(source)
        get=z.read
    runs,cohorts,entries=[],[],[]
    for spacing in SPACINGS:
        for seed in SEEDS:
            for mode in MODES:
                r,c,e=run_analysis(get,spacing,seed,mode)
                runs.append(r)
                cohorts.extend(c)
                entries.extend(e)
            assert runs[-1]['input_sha256']==runs[-2]['input_sha256']
    if source.is_file():
        z.close()
    write(out/'runs.csv',runs)
    write(out/'cohorts.csv',cohorts)
    write(out/'entries.csv',entries)
    if source.is_dir():
        with ZipFile(out/'packets.zip','x',compression=ZIP_DEFLATED) as z:
            for folder in sorted(source.iterdir()):
                if folder.is_dir():
                    for n in ('input.json','tags.json','result.json','samples.csv.gz','sumo.log'):
                        z.write(folder/n,folder.name+'/'+n)
    print(len(runs),'runs',len(cohorts),'cohort stages',len(entries),'entry records')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    main(args.source,args.out)
