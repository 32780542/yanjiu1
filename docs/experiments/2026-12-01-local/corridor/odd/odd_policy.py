"""Legal odd tails, local matching, and realized-count phase feedback."""
from functools import lru_cache
from math import sqrt

from lane_assignment import solve_slots
from noa import native_rules as r
from policy import balanced


def allowable(n, lanes, mirror=True):
    first = balanced(n,lanes)
    reflected = tuple(reversed(first))
    return (first,reflected) if mirror and first!=reflected else (first,)


def phases(counts):
    if len(counts)==2:
        if counts[0]>counts[1]:
            return ((0,.5),)
        if counts[1]>counts[0]:
            return ((.5,0),)
        return ((0,.5),(.5,0))
    return ((0,.5,0),)


@lru_cache(maxsize=512)
def fit(sources,x,d,options):
    candidates=[]
    for counts in options:
        lanes=tuple(j for j,n in enumerate(counts) for _ in range(n))
        for phase in phases(counts):
            steps=tuple(i+phase[j] for j,n in enumerate(counts) for i in range(n))
            origin=(sum(x)+d*sum(steps))/len(x)
            plan=solve_slots(sources,x,lanes,tuple(origin-d*offset for offset in steps))
            cost=(plan.total,plan.maximum,plan.repeaters,plan.squared_displacement_exact)
            candidates.append((cost,plan.target_lanes,tuple(steps[i] for i in plan.slot_indices)))
    return min(candidates,key=lambda t:t[0])[1:]


def decide(ego,neighbors,own,road,*,mirror):
    lanes=road.lanes_here-int(road.closure_x is not None)
    group=r._local_group(ego,neighbors)
    options=allowable(len(group),lanes,mirror)
    counts=tuple(sum(c.lane==j for c in group) for j in range(lanes))
    moving=any(abs(c.vy)>=.05 or abs(c.y-(c.lane+.5)*r.LANE_WIDTH)>.1 for c in group)
    if moving:
        own.recent_motion=ego.time
    stale=any(c.track in own.origins and c.lane!=own.origins[c.track][0] for c in group)
    speed_mean=sum(c.speed for c in group)/len(group)
    spacing=r.desired_spacing(speed_mean)
    repair=stale and counts not in options and ego.time-own.recent_motion>=1.5
    if lanes!=own.lanes or repair:
        own.origins.clear()
        own.lanes,own.recent_motion,own.anchor_spacing=lanes,ego.time,spacing
    own.origins={c.track:own.origins.get(c.track,(c.lane,c.x-ego.x,c.y,c.speed)) for c in group}
    group.sort(key=lambda c:(-own.origins[c.track][1],*own.origins[c.track][2:]))
    if counts in options and not moving and ego.pending_lane is None:
        # Stable, directly observed capacity. Both mirrors use the same
        # same-lane ranking. The majority lane must lead for odd alternation.
        group.sort(key=lambda c:(-c.x,c.y,c.speed))
        targets=tuple(c.lane for c in group)
        phase=phases(counts)[0]
        ranks=[0]*lanes
        steps=[]
        for lane in targets:
            steps.append(ranks[lane]+phase[lane])
            ranks[lane]+=1
    else:
        sources=tuple(own.origins[c.track][0] for c in group)
        x=tuple(own.origins[c.track][1] for c in group)
        targets,steps=fit(sources,x,own.anchor_spacing,options)
    i=group.index(ego)
    dest=targets[i]
    center=sum(c.x+spacing*offset for c,offset in zip(group,steps))/len(group)
    target_x=center-spacing*steps[i]
    acceleration=r.SHAPE_FREQUENCY**2*(target_x-ego.x)+2*r.SHAPE_FREQUENCY*(r.CRUISE-ego.speed)
    speed=max(0.,min(r.MAX_SPEED,ego.speed+r.CONTROL_STEP*max(-r.SHAPE_ACCEL_LIMIT,min(r.SHAPE_ACCEL_LIMIT,acceleration))))
    lane=ego.pending_lane
    if lane is None and ego.lane!=dest:
        neighbor=ego.lane+(1 if dest>ego.lane else -1)
        if r._clear(ego,neighbors,neighbor):
            lane=neighbor
    if road.closure_x is not None and ego.lane>=lanes:
        distance=max(0.,road.closure_x-ego.x-r.STANDSTILL)
        response=r.BRAKING*r.RESPONSE
        speed=min(speed,sqrt(response**2+2*r.BRAKING*distance)-response)
    return r.Command(min(speed,r.safe_speed(ego,neighbors)),lane,'refit' if repair else 'odd_fit',target_x)
