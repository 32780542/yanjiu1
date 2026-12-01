"""Only change to the frozen crop rule: negative evidence at an observed boundary."""
from functools import lru_cache
from math import sqrt
from crop_policy import by_lane,physical_fit,projected_match,r,templates

POSITION_TOLERANCE=2.  # Same maximum longitudinal fit error as corridor/measure.py.


@lru_cache(maxsize=4096)
def ends(template):
    last=template[-1][1]
    head=tuple(lane for lane,i in template if i==0)
    tail=tuple(lane for lane,i in template if i==last)
    return head,tail,last,sum(i for lane,i in template)/len(template)


def boundary_explanations(template,lanes,mean_x,d,x_low,x_high,tolerance=POSITION_TOLERANCE):
    """Return physical explanations for each end of a specific translated template."""
    if lanes!=3:
        return ('two_lane_mirror',),('two_lane_mirror',)
    head,tail,last,mean_half=ends(template)
    front_x=mean_x+mean_half*d/2
    tail_x=front_x-last*d/2
    if head==(0,2):
        front=('legal_true_front',)
    elif len(template)==1 and head in ((0,),(2,)):
        front=('possible_true_singleton',)
    else:
        # A leading middle car needs its preceding outer pair half a period
        # ahead. For one member of an outer pair, its mate has the same x.
        missing_x=front_x+(d/2 if head==(1,) else 0.)
        front=('hidden_ahead',) if missing_x+tolerance>x_high else ()
    if tail in ((0,),(2,)):
        # A real last layer may contain just one outer car (population 3q+1).
        # Cropping its mate is a separate hypothesis, admissible only outside
        # the rear field. The ego has no oracle for the full population.
        rear=('possible_true_single_outer_tail',)
        if tail_x-tolerance<x_low:
            rear+=('hidden_behind',)
    else:
        rear=('legal_true_tail',)
    return front,rear


def visible_choices(choices,group,ego,lanes,d):
    mean_x=sum(c.x for c in group)/len(group)
    low,high=ego.x-r.REAR_VIEW,ego.x+r.FRONT_VIEW
    return tuple(t for t in choices if all(boundary_explanations(t,lanes,mean_x,d,low,high)))


def decide(ego,neighbors,own,road,**unused):
    lanes=road.lanes_here-int(road.closure_x is not None)
    group=r._local_group(ego,neighbors)
    d=r.desired_spacing(sum(c.speed for c in group)/len(group))
    # If another connected member could lie outside the front sensor, the
    # starting phase and completeness of its outer pair are both unknown.
    front_clipped=ego.x+r.FRONT_VIEW-max(c.x for c in group)<=r.GROUP_GAP
    choices=templates(len(group),lanes,front_clipped)
    choices=visible_choices(choices,group,ego,lanes,d)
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
