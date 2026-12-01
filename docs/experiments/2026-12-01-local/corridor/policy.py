"""Single-car policies; only private local tracks, own memory and visible road."""
from dataclasses import dataclass, field
from functools import lru_cache
from math import sqrt

from noa import native_rules as r


@dataclass(frozen=True)
class RoadView:
    lanes_here: int
    closure_x: float | None
    opening_distance: float | None


@dataclass
class Own:
    native: r.Memory = field(default_factory=r.Memory)
    lanes: int | None = None
    # Own anonymous track -> lane and longitudinal order at first sight in this phase.
    origins: dict = field(default_factory=dict)
    gap_until: float = 0.
    gap_initial_speed: float = 0.
    gap_start: float = 0.
    gap_brake: float = 0.
    recent_motion: float = 0.
    anchor_spacing: float = 30.


def balanced(n, lanes):
    q, rem = divmod(n, lanes)
    order = (0, 2, 1) if lanes == 3 else (0, 1)
    return tuple(q + (lane in order[:rem]) for lane in range(lanes))


@lru_cache(maxsize=1024)
def assignment(sources, targets):
    from lane_assignment import solve_lanes
    return tuple(solve_lanes(sources, targets).target_lanes)


@lru_cache(maxsize=512)
def geometric_assignment(sources, positions, quotas, d):
    from lane_assignment import solve_slots
    lanes = tuple(lane for lane, count in enumerate(quotas) for i in range(count))
    def fit(odd_leads):
        offsets = tuple(i + .5 * ((lane + odd_leads) % 2) for lane,count in enumerate(quotas)
                        for i in range(count))
        center = (sum(positions)+d*sum(offsets))/len(positions)
        fitted = solve_slots(sources,positions,lanes,tuple(center-d*k for k in offsets))
        return fitted.squared_displacement, fitted.target_lanes, tuple(offsets[j] for j in fitted.slot_indices)
    options = [fit(0)]
    if len(quotas) == 2:
        options.append(fit(1))
    return min(options,key=lambda item:item[0])[1:]


def baseline(ego, neighbors, own, road):
    command, own.native = r.decide(ego, neighbors, own.native, 'transform',
                                    drop_x=road.closure_x, lane_count=road.lanes_here,
                                    downstream=road.lanes_here == 2)
    return command


def receiving_speed(ego, rows, group, target, own):
    from local_gap import Body, plan_gap
    if ego.time < own.gap_until:
        elapsed = min(3.,ego.time + .1 - own.gap_start)
        return max(0., own.gap_initial_speed - own.gap_brake * elapsed), 'gap_hold'
    # Receiver infers a potential entrant from geometry and its private fit.
    # Target commitment from another vehicle is never observed.
    entrants = [c for c in group if c is not ego and abs(c.lane - ego.lane) == 1
                and target[c.track] == ego.lane and 0 <= c.x - ego.x <= 25.]
    if not entrants or target[ego.track] != ego.lane:
        return r.MAX_SPEED, ''
    entrant = min(entrants, key=lambda c: (c.x, c.y, c.speed))
    on_lane = [c for c in rows if r._occupies(c, ego.lane, 0.)]
    lead = min((c for c in on_lane if c.x > ego.x), key=lambda c: c.x, default=None)
    rear = max((c for c in on_lane if c.x < ego.x), key=lambda c: c.x, default=None)
    def relative(c):
        return Body(c.x - ego.x, c.speed) if c is not None else None
    plan = plan_gap(ego.speed, relative(entrant), relative(lead), relative(rear))
    if not plan.feasible or plan.brake < .01:
        return r.MAX_SPEED, 'gap_' + plan.reason
    own.gap_start, own.gap_until = ego.time, ego.time + 4.
    own.gap_initial_speed, own.gap_brake = ego.speed, plan.brake
    return max(0., ego.speed - .1 * plan.brake), 'gap_start'


def matched(ego, neighbors, own, road, *, use_gap=False, geometry=False, fit_slots=None):
    lanes = road.lanes_here - int(road.closure_x is not None)
    group = list(reversed(r._local_group(ego, neighbors)))
    quotas = balanced(len(group),lanes)
    observed = tuple(sum(c.lane == lane for c in group) for lane in range(lanes))
    moving = any(abs(c.vy) >= .05 or abs(c.y - (c.lane+.5)*r.LANE_WIDTH) > .1 for c in group)
    if moving:
        own.recent_motion = ego.time
    stale = any(c.track in own.origins and c.lane != own.origins[c.track][0] for c in group)
    # Actual occupancy can disagree with this ego's initial fit after staggered
    # preview or occlusion. Refit once motions settle and an observed cut remains.
    repair = geometry and stale and observed != quotas and ego.time - own.recent_motion >= 1.5
    if own.lanes != lanes or repair:
        own.origins.clear()
        own.gap_until = 0.
        own.lanes = lanes
        own.recent_motion = ego.time
        own.anchor_spacing = r.desired_spacing(sum(c.speed for c in group)/len(group))
    own.origins = {c.track: own.origins.get(c.track, (c.lane, c.x - ego.x, c.y, c.speed)) for c in group}
    # Stabilize ties while this member remains visible. A later arrival
    # receives its own first relative observation, so local fits may differ.
    group.sort(key=lambda c: (-own.origins[c.track][1], *own.origins[c.track][2:]))
    sources = tuple(own.origins[c.track][0] for c in group)
    if geometry:
        positions = tuple(own.origins[c.track][1] for c in group)
        fit = geometric_assignment if fit_slots is None else fit_slots
        fitted, multiple = fit(sources, positions, quotas, own.anchor_spacing)
        if observed == quotas and not moving and ego.pending_lane is None:
            # Ego observes a complete local layer. Use current, physical same-
            # lane order and the common even-lane phase for shape control.
            # This removes inconsistent phase choices after asynchronous fits.
            group.sort(key=lambda c:(-c.x,c.y,c.speed))
            fitted = tuple(c.lane for c in group)
            rank = [0]*lanes
            multiples = []
            for lane in fitted:
                multiples.append(rank[lane]+.5*(lane%2))
                rank[lane] += 1
            multiple = tuple(multiples)
    else:
        aligned = quotas + (0,) * max(0, max(sources) + 1 - len(quotas))
        fitted = assignment(sources, aligned)
    target = {c.track: dest for c, dest in zip(group, fitted)}
    dest = target[ego.track]
    mean_speed = sum(c.speed for c in group) / len(group)
    d = r.desired_spacing(mean_speed)
    counts = [0] * lanes
    offsets = {}
    for i,c in enumerate(group):
        lane = target[c.track]
        offsets[c.track] = (multiple[i] if geometry else counts[lane] + .5 * (lane % 2)) * d
        counts[lane] += 1
    center = sum(c.x + offsets[c.track] for c in group) / len(group)
    target_x = center - offsets[ego.track]
    acceleration = r.SHAPE_FREQUENCY ** 2 * (target_x - ego.x) + 2 * r.SHAPE_FREQUENCY * (r.CRUISE - ego.speed)
    speed = min(r.MAX_SPEED, max(0., ego.speed + r.CONTROL_STEP *
                    max(-r.SHAPE_ACCEL_LIMIT, min(r.SHAPE_ACCEL_LIMIT, acceleration))))
    lane = ego.pending_lane
    if lane is None and ego.lane != dest:
        adjacent = ego.lane + (1 if dest > ego.lane else -1)
        if r._clear(ego, neighbors, adjacent):
            lane = adjacent
    if road.closure_x is not None and ego.lane >= lanes:
        available = max(0., road.closure_x - ego.x - r.STANDSTILL)
        braking_response = r.BRAKING * r.RESPONSE
        speed = min(speed, sqrt(braking_response ** 2 + 2 * r.BRAKING * available) - braking_response)
    reason = 'refit' if repair else 'matched'
    if use_gap and (road.closure_x is not None or ego.time < own.gap_until):
        cap, signal = receiving_speed(ego, neighbors, group, target, own)
        speed = min(speed, cap)
        reason = signal or reason
    return r.Command(min(speed, r.safe_speed(ego, neighbors)), lane, reason, target_x,
                     formation_state=int(len(group) > 1))
