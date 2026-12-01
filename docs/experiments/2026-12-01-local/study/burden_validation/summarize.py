"""Fixed denominators, matched inputs and individual burdens from the physical runs."""
from collections import Counter, defaultdict
import csv
import gzip
from io import StringIO
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from validate import HERE, JOBS, MODES, compare_prior, record_path, tape_for


def csv_text(rows):
    stream=StringIO(newline='')
    w=csv.DictWriter(stream,fieldnames=rows[0],lineterminator='\n')
    w.writeheader()
    w.writerows(rows)
    return stream.getvalue()


def totals(rows):
    m=Counter(r['mode'] for r in rows)
    assert len(m)==1
    strict=[r for r in rows if r['strict'] and r['balanced']]
    valid=[r for r in rows if r['complete']]
    assert all(r['complete'] for r in strict)
    return dict(mode=rows[0]['mode'],tested=len(rows),complete=len(valid),
        missing=len(rows)-len(valid),balanced=sum(r['balanced'] for r in rows),strict=len(strict),
        complete_not_strict=len(valid)-len(strict),strict_total_floor=sum(r['C']==r['size'] for r in strict),
        strict_total_max_floor=sum(r['C']==r['size'] and r['B']==2 for r in strict),
        strict_exact=sum(r['hit'] for r in rows),
        strict_exact_without_intra=sum(r['hit'] and r['within_either']==0 for r in strict),
        strict_exact_with_intra=sum(r['hit'] and r['within_either']>0 for r in strict),
        strict_with_any_intra=sum(r['within_either']>0 for r in strict),
        strict_with_any_cross_stage=sum(r['cross_stage']>0 for r in strict),
        strict_repeated_people=sum(r['R'] for r in strict),
        strict_within_either_people=sum(r['within_either'] for r in strict),
        strict_cross_only_people=sum(r['cross_stage_only'] for r in strict),
        strict_both_stages_move_people=sum(r['cross_stage'] for r in strict),
        collision_cases=sum(bool(r['collided']) for r in rows),
        teleport_cases=sum(bool(r['teleported']) for r in rows),
        not_all_exit=sum(r['arrived']!=r['size'] for r in rows))


def summarize():
    people=[]
    metrics=[]
    pairs=defaultdict(dict)
    loaded=0
    verified_prior=0
    archive=HERE/'records.zip'
    use_old=archive.exists() and not all(record_path(job).is_file() for job in JOBS)
    package=ZipFile(archive) if use_old else ZipFile(archive.with_suffix('.partial'),'w',
                                                      compression=ZIP_DEFLATED,compresslevel=7)
    with package as z:
        for job in JOBS:
            p=record_path(job)
            name=p.name.removesuffix('.gz')
            if use_old:
                raw=z.read(name)
            else:
                raw=gzip.decompress(p.read_bytes())
                z.writestr(name,raw)
            record=json.loads(raw)
            r=record['metrics']
            verified_prior+=compare_prior(job,record)
            loaded+=record['origin']=='archive'
            form=record['vectors'].get('form')
            a=record['vectors'].get('contract')
            b=record['vectors'].get('expand')
            base={v['vehicle_id']:v['lane'] for v in tape_for(r['size'],r['spacing'],r['seed'])}
            at={}
            for name,end in record['ticks'].items():
                lanes=dict(base)
                for tick,key,old,new in record['events']:
                    if tick<=end:
                        assert lanes[key]==old
                        lanes[key]=new
                at[name]=lanes
            bridge=0
            for i,car in enumerate(record['ids']):
                aa=a[i] if a is not None else None
                bb=b[i] if b is not None else None
                s,m,e=(at.get(k,{}).get(car) for k in ('upstream','middle','expanded'))
                bridge+=int((s,m,e)==(2,1,2))
                people.append(dict(seed=r['seed'],size=r['size'],spacing=r['spacing'],mode=r['mode'],
                                   id=car,form=form[i] if form is not None else None,contract=aa,expand=bb,
                                   upstream_lane=s,middle_lane=m,expanded_lane=e,
                                   cumulative=aa+bb if aa is not None and bb is not None else None))
            r['lane2_via1_back_to2']=bridge if r['complete'] else None
            if r['balanced'] and r['contract_max']<=1 and r['expand_max']<=1:
                assert bridge>=r['size']//6
            metrics.append(r)
            pairs[job[:3]][job[3]]=r
    if not use_old:
        archive.with_suffix('.partial').replace(archive)
    groups=defaultdict(list)
    for r in metrics:
        groups[r['mode'],0].append(r)
        groups[r['mode'],r['size']].append(r)
    results=[dict(size=n or 'all',**totals(rows)) for (mode,n),rows in sorted(groups.items())]
    pair_rows=[]
    for mode in MODES[1:]:
        outcomes=Counter()
        for runs in pairs.values():
            assert set(runs)==set(MODES)
            assert len({(r['first_frame'],r['input_sha']) for r in runs.values()})==1
            ref,alt=runs['baseline'],runs[mode]
            outcomes['both_strict']+=bool(ref['strict'] and alt['strict'])
            outcomes['both_hit']+=bool(ref['hit'] and alt['hit'])
            outcomes['only_baseline_hit']+=bool(ref['hit'] and not alt['hit'])
            outcomes['only_alternative_hit']+=bool(alt['hit'] and not ref['hit'])
            outcomes['neither_hit']+=bool(not alt['hit'] and not ref['hit'])
        pair_rows.append(dict(mode=mode,paired_inputs=len(pairs),**outcomes))
    (HERE/'summary.csv').write_text(csv_text(results),encoding='utf8')
    (HERE/'paired.csv').write_text(csv_text(pair_rows),encoding='utf8')
    (HERE/'cases.csv').write_text(csv_text(metrics),encoding='utf8')
    (HERE/'people.csv.gz').write_bytes(gzip.compress(csv_text(people).encode(),mtime=0))
    proof=dict(runs=len(metrics),matched_inputs=len(pairs),per_car_rows=len(people),
               physical_vehicle_frames=sum(r['samples'] for r in metrics),original_records_matched=verified_prior,
               first_seed_raw_archives_reused=loaded,physical_reruns=len(metrics)-loaded)
    (HERE/'audit.json').write_text(json.dumps(proof,indent=2)+'\n',encoding='utf8')
    examples={}
    def compact(r):
        return {k:r[k] for k in ('seed','size','spacing','mode','strict','balanced','C','B','R',
                                  'contract_max','expand_max','within_either','cross_stage',
                                  'cross_stage_only','lane2_via1_back_to2')}
    for runs in pairs.values():
        preview=runs['preview']
        if preview['hit']:
            for mode in ('geometry','baseline','cropped','visible'):
                alt=runs[mode]
                if (alt['strict'] and alt['C']==alt['size'] and alt['B']==2 and alt['R']>alt['size']//6):
                    examples.setdefault('same_C_B_different_repeaters',[compact(preview),compact(alt)])
        for r in runs.values():
            if r['strict'] and r['C']==r['size'] and r['B']>2:
                examples.setdefault('optimal_total_bottleneck_exceeded',compact(r))
            if not r['complete']:
                examples.setdefault('missing_checkpoint',compact(r))
    (HERE/'examples.json').write_text(json.dumps(examples,indent=2)+'\n',encoding='utf8')
    print(proof)
    for r in results:
        if r['size']=='all':
            print(r)


if __name__=='__main__':
    summarize()
