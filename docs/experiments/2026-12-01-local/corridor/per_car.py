"""Expand private first sightings and measured boundaries into an evaluator table."""
import csv
import json
from pathlib import Path
from zipfile import ZipFile

HERE=Path(__file__).resolve().parent


def export(archive,out):
    rows=[]
    with ZipFile(archive) as z:
        for path in sorted(s for s in z.namelist() if s.endswith('/result.json')):
            d=json.loads(z.read(path))
            s,p=d['snapshots'],d['phases']
            for key in sorted(d['entered']):
                start=d['first_closure'][key]
                opened=d['first_opening'][key]
                def count(t0,t1):
                    return sum(abs(e['new']-e['old']) for e in d['crossings']
                               if e['id']==key and t0<e['t']<=t1)
                rows.append(dict(case=d['case'],seed=d['seed'],mode=d['mode'],vehicle_id=key,
                    initial_lane=s['initial']['cars'][key]['lane'],upstream_lane=s['upstream']['cars'][key]['lane'],
                    middle_lane=s['middle']['cars'][key]['lane'],final_lane=s['expanded']['cars'][key]['lane'],
                    formation=p['form']['by_car'][key] if 'form' in p else None,
                    contract=p['contract']['by_car'][key],expand=p['expand']['by_car'][key],
                    contract_and_expand=p['contract']['by_car'][key]+p['expand']['by_car'][key],
                    own_closure_seen_s=start['t'],own_closure_x=start['x'],own_lane_at_closure=start['lane'],
                    observed_counts_at_closure='/'.join(map(str,start['visible_counts'])),
                    own_closure_sight_to_middle=count(start['t'],s['middle']['t']),
                    own_opening_seen_s=opened['t'],own_opening_x=opened['x'],
                    observed_counts_at_opening='/'.join(map(str,opened['visible_counts'])),
                    own_opening_sight_to_expanded=count(opened['t'],s['expanded']['t']),
                    after_final_snapshot=count(s['expanded']['t'],d['stop_s'])))
    with out.open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)


if __name__=='__main__':
    export(HERE/'data'/'raw.zip',HERE/'data'/'vehicles.csv')
