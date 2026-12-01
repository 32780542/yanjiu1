"""Pool observations over fixed design strata and retain one auditable row per car."""
import argparse
from collections import Counter
import csv
import gzip
import json
from pathlib import Path
import shutil
from study import HERE,FLOWS,write
from observation import ROAD_STAGES

BANDS=((1,1),(2,6),(7,12),(13,24),(25,48),(49,96),(97,10**9))
BAND_NAMES=('1','2-6','7-12','13-24','25-48','49-96','97+')


def read(path):
    with (gzip.open if path.suffix=='.gz' else open)(path,'rt',encoding='utf8',newline='') as f:
        return list(csv.DictReader(f))


def band(n):
    return next(label for (low,high),label in zip(BANDS,BAND_NAMES) if low<=n<=high)


def summary(rows):
    coverage=Counter(r['coverage'] for r in rows)
    middle=[r for r in rows if int(r['ego_lane'])==1]
    eligible=[r for r in rows if r['eligible']=='1']
    acts=Counter(r['fixed_common'] for r in eligible)
    no=Counter(r['fixed_actual'] for r in eligible if r['fixed_common']=='none')
    direction=Counter(r['fixed_actual'] for r in eligible)
    world=[r for r in rows if r['world_eligible']=='1']
    wacts=Counter(r['world_fixed_common'] for r in world)
    wno=Counter(r['world_fixed_actual'] for r in world if r['world_fixed_common']=='none')
    return dict(observations=len(rows),certified=coverage['certified'],whole_uncertified=coverage['whole_uncertified'],
        omitted=coverage['omitted'],actual_full=coverage['certified']+coverage['whole_uncertified'],
        visible_beyond_local=sum(r['n_visible']!=r['n_local'] for r in rows),
        middle=len(middle),middle_eligible=len(eligible),middle_excluded=len(middle)-len(eligible),
        common_none=acts['none'],common_only_to_zero=acts['to_zero'],common_only_stay=acts['stay'],
        common_both=acts['both'],actual_only_to_zero=direction['to_zero'],actual_only_stay=direction['stay'],
        actual_both=direction['both'],none_true_only_to_zero=no['to_zero'],none_true_only_stay=no['stay'],
        none_true_both=no['both'],same_actions_as_true=sum(r['fixed_common']==r['fixed_actual'] for r in eligible),
        even_eligible=sum(int(r['k'])%2==0 for r in eligible),
        even_none=sum(int(r['k'])%2==0 and r['fixed_common']=='none' for r in eligible),
        odd_eligible=sum(int(r['k'])%2==1 for r in eligible),
        odd_common_changes_with_q=sum(r['fixed_common']!=r['mirror_common'] for r in eligible),
        ego_lane_index_vs_world=sum(r['ego_lane']!=r['ego_physical_lane'] for r in rows),
        any_chain_lane_index_vs_world=sum(int(r['in_full_lane_index_vs_world'])>0 for r in rows),
        world_middle=sum(r['ego_physical_lane']=='1' for r in rows),world_eligible=len(world),
        world_common_none=wacts['none'],world_common_only_to_zero=wacts['to_zero'],world_common_only_stay=wacts['stay'],
        world_common_both=wacts['both'],world_none_true_only_to_zero=wno['to_zero'],
        world_none_true_only_stay=wno['stay'],world_none_true_both=wno['both'],
        both_readings_eligible=sum(r['world_eligible']=='1' for r in eligible),
        different_common_between_readings=sum(r['world_eligible']=='1' and r['world_fixed_common']!=r['fixed_common'] for r in eligible),
        different_actual_between_readings=sum(r['world_eligible']=='1' and r['world_fixed_actual']!=r['fixed_actual'] for r in eligible))


def aggregate(root,out):
    progress=json.loads((root/'progress.json').read_bytes())
    out.mkdir(parents=True,exist_ok=True)
    records=[]; examples=[]; case_summaries=[]
    for c in progress['complete']:
        d=root/'cases'/f"f{c['flow']}_s{c['seed']}_geometry"
        rows=read(d/'observations.csv.gz')
        for r in rows:
            r['size']=band(int(r['k']))
        assert len(rows)==c['first_closure']
        case_summaries.append(dict(**c,**summary(rows)))
        records.extend(rows)
        with gzip.open(d/'frames.jsonl.gz','rt',encoding='utf8') as f:
            examples.extend(json.loads(line) for line in f)
    write(out/'by_tape.csv',case_summaries)
    write(out/'observations.csv.gz',records)
    with gzip.open(out/'representatives.jsonl.gz','wt',encoding='utf8') as f:
        for rep in examples:
            f.write(json.dumps(rep,separators=(',',':'))+'\n')
    write(out/'example_index.csv',[{**{k:r[k] for k in ('flow','seed','t_s','id')},'tags':' '.join(r['tags'])} for r in examples])
    for name in ('frozen','progress'):
        shutil.copy2(root/(name+'.json'),out/(name+'.json'))
    strata=[]
    for flow in ('all',*map(str,FLOWS)):
        subset=[r for r in records if flow=='all' or r['flow']==flow]
        for stage in ('all',*ROAD_STAGES):
            phases=[r for r in subset if stage=='all' or r['road_stage']==stage]
            for size in ('all',*BAND_NAMES):
                rows=[r for r in phases if size=='all' or r['size']==size]
                strata.append(dict(flow=flow,road_stage=stage,size=size,**summary(rows)))
    write(out/'strata.csv',strata)
    actions=Counter((r['flow'],r['road_stage'],r['size'],'odd' if int(r['k'])%2 else 'even',name,target,
                     r[pref+target+'_common'],r[pref+target+'_actual']) for r in records
                    for pref,name in [('','sensor'),('world_','world')] if r[pref+'eligible']=='1'
                    for target in ('fixed','mirror'))
    write(out/'actions.csv',[dict(flow=f,road_stage=s,size=b,parity=p,reading=name,target=q,common=cm,actual=a,observations=n)
                             for (f,s,b,p,name,q,cm,a),n in sorted(actions.items())])
    print(len(records),'first observations,',len(case_summaries),'tapes,',len(examples),'stored example frames')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    aggregate(args.root,args.out)
