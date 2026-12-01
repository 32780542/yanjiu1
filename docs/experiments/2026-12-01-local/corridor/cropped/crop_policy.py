"""Fit distinct slots of one contiguous section of a staggered lattice."""
from functools import lru_cache
from itertools import combinations
from math import sqrt

from lane_assignment import solve_slots
from noa import native_rules as r


@lru_cache(maxsize=256)
def templates(n, lanes, front_clipped):
    """Return (lane, half-period index) tuples. No interior phase may be skipped."""
    bands=((0,), (1,)) if lanes==2 else ((0,2), (1,))
    heads=range(2) if lanes==2 or front_clipped else (0,)
    found=set()
    for head in heads:
        first=bands[head]
        # The real front of a complete three-lane formation begins with both
        # outer lanes, except when only one car is present in the whole view.
        sizes=range(1,min(n,len(first))+1) if front_clipped else (min(n,len(first)),)
        for size in sizes:
            for first_lanes in combinations(first,size):
                rows=tuple((lane,0) for lane in first_lanes)
                if len(rows)==n:
                    found.add(rows)
                    continue
                index=1
                while True:
                    band=bands[(head+index)%2]
                    remaining=n-len(rows)
                    if remaining<=len(band):
                        for tail in combinations(band,remaining):
                            found.add(rows+tuple((lane,index) for lane in tail))
                        break
                    rows+=tuple((lane,index) for lane in band)
                    index+=1
    return tuple(sorted(found))


def by_lane(group, lanes):
    return [sorted((c for c in group if c.lane==j),key=lambda c:-c.x) for j in range(lanes)]


def physical_fit(group,cols,choices,d):
    """Order-preserving least squares in each actual lane, up to translation."""
    best=None
    for template in choices:
        targets=tuple(tuple(index for lane,index in template if lane==j) for j in range(len(cols)))
        if any(len(col)!=len(target) for col,target in zip(cols,targets)):
            continue
        offsets={c.track:index for col,target in zip(cols,targets) for c,index in zip(col,target)}
        if len(offsets)!=len(group):
            continue
        origin=sum(c.x+offsets[c.track]*d/2 for c in group)/len(group)
        errors=[origin-c.x-offsets[c.track]*d/2 for c in group]
        loss=sum(v*v for v in errors)
        if best is None or loss<best[0]:
            best=loss,origin,offsets
    return best


@lru_cache(maxsize=1024)
def projected_match(sources,x,d,choices):
    best=None
    for template in choices:
        lanes,indices=zip(*template)
        origin=(sum(x)+sum(indices)*d/2)/len(x)
        fitted=solve_slots(sources,x,lanes,tuple(origin-i*d/2 for i in indices))
        objective=(fitted.total,fitted.maximum,fitted.repeaters,fitted.squared_displacement_exact)
        if best is None or objective<best[0]:
            best=objective,fitted.target_lanes,tuple(indices[j] for j in fitted.slot_indices)
    return best[1:]


def decide(ego,neighbors,own,road,**unused):
    lanes=road.lanes_here-int(road.closure_x is not None)
    group=r._local_group(ego,neighbors)
    d=r.desired_spacing(sum(c.speed for c in group)/len(group))
    # If another connected member could lie outside the front sensor, the
    # starting phase and completeness of its outer pair are both unknown.
    front_clipped=ego.x+r.FRONT_VIEW-max(c.x for c in group)<=r.GROUP_GAP
    choices=templates(len(group),lanes,front_clipped)
    cols=by_lane(group,lanes)
    fit=physical_fit(group,cols,choices,d)
    moving=any(abs(c.vy)>=.05 or abs(c.y-(c.lane+.5)*r.LANE_WIDTH)>.1 for c in group)
    if moving:
        own.recent_motion=ego.time
    stale=any(c.track in own.origins and c.lane!=own.origins[c.track][0] for c in group)
    if own.lanes!=lanes or (stale and fit is None and ego.time-own.recent_motion>=1.5):
        own.origins.clear()
        own.lanes,own.recent_motion,own.anchor_spacing=lanes,ego.time,d
    own.origins={c.track:own.origins.get(c.track,(c.lane,c.x-ego.x,c.y,c.speed)) for c in group}
    if fit is not None and ego.pending_lane is None and not moving:
        _,origin,offsets=fit
        target_x=origin-offsets[ego.track]*d/2
        dest=ego.lane
        reason='crop_observed'
    else:
        group.sort(key=lambda c:(-own.origins[c.track][1],*own.origins[c.track][2:]))
        sources=tuple(own.origins[c.track][0] for c in group)
        x=tuple(own.origins[c.track][1] for c in group)
        chosen,indices=projected_match(sources,x,own.anchor_spacing,choices)
        i=group.index(ego)
        dest=chosen[i]
        origin=(sum(c.x for c in group)+sum(indices)*d/2)/len(group)
        target_x=origin-indices[i]*d/2
        reason='crop_match'
    acceleration=r.SHAPE_FREQUENCY**2*(target_x-ego.x)+2*r.SHAPE_FREQUENCY*(r.CRUISE-ego.speed)
    speed=max(0.,min(r.MAX_SPEED,ego.speed+r.CONTROL_STEP*max(-r.SHAPE_ACCEL_LIMIT,min(r.SHAPE_ACCEL_LIMIT,acceleration))))
    lateral=ego.pending_lane
    if lateral is None and ego.lane!=dest:
        adjacent=ego.lane+(1 if dest>ego.lane else -1)
        if r._clear(ego,neighbors,adjacent):
            lateral=adjacent
    if road.closure_x is not None and ego.lane>=lanes:
        available=max(0.,road.closure_x-ego.x-r.STANDSTILL)
        response=r.BRAKING*r.RESPONSE
        speed=min(speed,sqrt(response**2+2*r.BRAKING*available)-response)
    return r.Command(min(speed,r.safe_speed(ego,neighbors)),lateral,reason,target_x)
