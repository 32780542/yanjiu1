"""Ideal full formations, arbitrary subwindows and three explicit internal defects."""
import json
from dataclasses import replace
from pathlib import Path
from experiment import corridor
from crop_policy import by_lane,decide,physical_fit,templates
from noa import native_rules as r
from policy import Own,RoadView,matched

HERE=Path(__file__).resolve().parent


def ideal(n,lanes,v,mirror):
    seq=((0,),(1,)) if lanes==2 else ((0,2),(1,))
    result=[]
    half=0
    while len(result)<n:
        for lane in seq[half%2]:
            lane=lanes-1-lane if mirror else lane
            result.append(r.Vehicle(len(result),512-half*r.desired_spacing(v)/2,(lane+.5)*3.3,v,lane))
            if len(result)==n:
                break
        half+=1
    return result


def run():
    count=windows=0
    worst=worst_cruise=0.
    comparison={}
    for n in range(1,37):
        for lanes in (2,3):
            for mirror in (False,True):
                for v in (7.,20.,28.8,33.):
                    cars=ideal(n,lanes,v,mirror)
                    for ego in cars:
                        rows=tuple(c for c in cars if c!=ego and -100.<=c.x-ego.x<=200.)
                        road=RoadView(lanes,None,None)
                        cmd=decide(ego,rows,Own(),road)
                        err=abs(cmd.target_x-ego.x)
                        assert err<1e-8 and cmd.lane is None,(n,lanes,mirror,ego.track)
                        worst=max(worst,err)
                        if v==r.CRUISE:
                            worst_cruise=max(worst_cruise,abs(cmd.speed-v))
                        if n==24 and v==r.CRUISE and not mirror:
                            base=matched(ego,rows,Own(),road,geometry=True)
                            sample=comparison.setdefault(lanes,dict(nonzero=0,max_m=0.))
                            flaw=abs(base.target_x-ego.x)
                            sample['nonzero']+=flaw>1e-7
                            sample['max_m']=max(sample['max_m'],flaw)
                        count+=1
    for lanes in (2,3):
        for mirror in (False,True):
            cars=ideal(36,lanes,r.CRUISE,mirror)
            for lo in range(len(cars)):
                for hi in range(lo+1,len(cars)+1):
                    group=cars[lo:hi]
                    fit=physical_fit(group,by_lane(group,lanes),templates(len(group),lanes,True),r.desired_spacing(r.CRUISE))
                    assert fit is not None and fit[0]<1e-15
                    assert len({(c.lane,fit[2][c.track]) for c in group})==len(group)
                    windows+=1
    cars=ideal(15,3,r.CRUISE,False)
    defects={}
    for name,remove in [('middle_slot',[8]),('one_of_outer_pair',[6]),('entire_layer',[6,7,8])]:
        group=[c for i,c in enumerate(cars) if i not in remove]
        fit=physical_fit(group,by_lane(group,3),templates(len(group),3,True),r.desired_spacing(r.CRUISE))
        assert fit is None or fit[0]>1.
        defects[name]='incompatible_lane_counts' if fit is None else fit[0]
    group=list(cars)
    group[3]=replace(group[3],x=group[0].x)
    fit=physical_fit(group,by_lane(group,3),templates(len(group),3,True),r.desired_spacing(r.CRUISE))
    assert fit is not None and fit[0]>1. and fit[2][group[3].track]!=fit[2][group[0].track]
    defects['duplicate_same_lane_coordinate']=fit[0]
    return dict(controller_checks=count,all_contiguous_subwindows=windows,max_position_error_m=worst,
        max_cruise_speed_error_mps=worst_cruise,frozen_24_examples=comparison,interior_defects=defects)


if __name__=='__main__':
    print(json.dumps(run(),indent=2))
