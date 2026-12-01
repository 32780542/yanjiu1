"""Replay one recorded failure. Annotate the actual ego decision only after it is computed."""
import argparse
import csv
import json
from pathlib import Path
from zipfile import ZipFile
from experiment import HERE,corridor,initial
from crop_policy import by_lane,decide,physical_fit,projected_match,r,templates


def replay(out,table):
    key='n24_d24_s120101_cropped'
    with ZipFile(HERE/'data'/'cropped.zip') as z:
        original=json.loads(z.read(key+'/result.json'))
    stop=original['snapshots']['expanded']
    rows=[]
    def trace(ego,peers,own,road,**kw):
        action=decide(ego,peers,own,road,**kw)
        if ego.time!=stop['t']:
            return action
        group=r._local_group(ego,peers)
        clipped=ego.x+r.FRONT_VIEW-max(c.x for c in group)<=r.GROUP_GAP
        rear=ego.x-min(c.x for c in group)>=r.REAR_VIEW-r.GROUP_GAP
        d=r.desired_spacing(sum(c.speed for c in group)/len(group))
        choices=templates(len(group),3,clipped)
        cols=by_lane(group,3)
        fit=physical_fit(group,cols,choices,d)
        if action.reason=='crop_observed':
            destination=ego.lane
            group_goal=tuple(len(col) for col in cols)
            expected=[]
        else:
            group.sort(key=lambda c:(-own.origins[c.track][1],*own.origins[c.track][2:]))
            sources=tuple(own.origins[c.track][0] for c in group)
            x=tuple(own.origins[c.track][1] for c in group)
            chosen,_=projected_match(sources,x,own.anchor_spacing,choices)
            destination=chosen[group.index(ego)]
            group_goal=tuple(chosen.count(j) for j in range(3))
            expected=[(c,lane) for c,lane in zip(group,chosen) if lane!=c.lane]
        # World ID joins the offline diagnostic after action selection.
        k,physical=min(stop['cars'].items(),key=lambda item:abs(item[1]['x']-ego.x)+abs(item[1]['y']-ego.y))
        assert abs(physical['x']-ego.x)+abs(physical['y']-ego.y)<1e-6
        inferred=[]
        for c,lane in expected:
            who,measured=min(stop['cars'].items(),key=lambda item:abs(item[1]['x']-c.x)+abs(item[1]['y']-c.y))
            assert abs(measured['x']-c.x)+abs(measured['y']-c.y)<1e-6
            inferred.append(f'{who}:{c.lane}>{lane}')
        rows.append(dict(id=k,x_m=ego.x,lane=ego.lane,group_size=len(group),potential_front_clip=int(clipped),
                         potential_rear_clip=int(rear),current_counts='/'.join(str(len(c)) for c in cols),
                         unused_front_view_m=ego.x+r.FRONT_VIEW-max(c.x for c in group),
                         unused_rear_view_m=min(c.x for c in group)-(ego.x-r.REAR_VIEW),
                         current_occupancy_has_template=int(fit is not None),reason=action.reason,
                         matched_counts='/'.join(map(str,group_goal)),desired_lane=destination,
                         inferred_others=' '.join(inferred),requested_lane=action.lane,target_dx_m=action.target_x-ego.x,
                         dx_if_physical_fit=fit[1]-fit[2][ego.track]*d/2-ego.x if fit is not None else None,
                         full_local_fit_sse_m2=fit[0] if fit is not None else None,
                         full_local_fit_max_m=max(abs(fit[1]-c.x-fit[2][c.track]*d/2) for c in group)
                                              if fit is not None else None))
        return action
    corridor.demand=lambda case,seed:initial(24,24,120101)
    corridor.matched=trace
    corridor.run('cropped','holdout',120101,out)
    assert json.loads((out/'result.json').read_bytes())==original and len(rows)==24
    with table.open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,rows[0]);w.writeheader();w.writerows(sorted(rows,key=lambda r:-r['x_m']))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    p.add_argument('table',type=Path)
    args=p.parse_args()
    replay(args.out,args.table)
