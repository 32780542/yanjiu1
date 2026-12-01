"""Replay the exact old boundary ambiguity and read the new counterexample frame."""
import json
from zipfile import ZipFile
from run_visible import HERE,CROPPED
from visible_policy import by_lane,ends,physical_fit,r,templates,visible_choices


def evidence():
    with ZipFile(CROPPED/'data'/'cropped.zip') as z:
        old=json.loads(z.read('n24_d24_s120101_cropped/result.json'))['snapshots']['expanded']
    cars={k:r.Vehicle(i,c['x'],c['y'],c['v'],c['lane']) for i,(k,c) in enumerate(old['cars'].items())}
    rows={}
    for k in ('v13','v15','v19','v20'):
        ego=cars[k]
        neighbors=[c for c in cars.values() if c!=ego and -r.REAR_VIEW<=c.x-ego.x<=r.FRONT_VIEW]
        group=r._local_group(ego,neighbors)
        centroid=sum(c.x for c in group)/len(group)
        d=r.desired_spacing(sum(c.speed for c in group)/len(group))
        high=ego.x+r.FRONT_VIEW
        candidates=templates(len(group),3,high-max(c.x for c in group)<=r.GROUP_GAP)
        old_ok=[t for t in candidates if physical_fit(group,by_lane(group,3),(t,),d) is not None]
        new_ok=visible_choices(old_ok,group,ego,3,d)
        rows[k]=dict(front_limit=high,old_count_compatible=len(old_ok),new_count_compatible=len(new_ok),
                     predicted_first_x=[centroid+ends(t)[-1]*d/2 for t in old_ok])
    with ZipFile(HERE/'data'/'n24_d40_s120101.zip') as z:
        new=json.loads(z.read('result.json'))
    failed={}
    for s in ('upstream','expanded'):
        snap=new['snapshots'][s]
        cars=snap['cars']
        front=max(c['x'] for c in cars.values())
        rear_offsets=[round(front-min(c['x'] for c in cars.values() if c['lane']==i),3) for i in range(3)]
        failed[s]=dict(time_s=snap['t'],counts=snap['geometry']['counts'],
                       fit_max_m=snap['geometry']['fit_max_error_m'],rear_offsets_m=rear_offsets)
    return dict(old_9_8_7_frame=dict(t=old['t'],observers=rows),new_failure=failed)


if __name__=='__main__':
    print(json.dumps(evidence(),indent=2))
