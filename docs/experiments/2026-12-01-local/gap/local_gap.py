"""Local receiver yielding for one visible insertion immediately ahead of it.

Front-bumper coordinates, seconds and SI speeds. Absent neighbors mean that
the visible road segment is clear over the requested horizon.
"""
from dataclasses import dataclass
from math import floor, isfinite


@dataclass(frozen=True)
class Body:
    dx: float
    speed: float


@dataclass(frozen=True)
class Plan:
    feasible: bool
    brake: float
    reason: str
    initial_speed: float
    prep: float

    def speed_at(self, t):
        return self.initial_speed - self.brake * max(0, min(t, self.prep))


def plan_gap(receiver_speed, entrant, leader=None, follower=None, *, prep=3.,
             lateral=1., clearance=8., following_clearance=5.5, max_brake=2.,
             max_speed_loss=4.5, speed_floor=0., terminal_only=False):
    """Minimum constant brake before merging, then hold the attained speed.

    Others coast at observed speeds. Check the lane's front and rear throughout
    preparation and merging. For the comparison only, terminal_only checks
    entrant clearances at the end, preserving the receiver's own constraints.
    """
    nums = (receiver_speed, prep, lateral, clearance, following_clearance,
            max_brake, max_speed_loss, speed_floor)
    if not all(isfinite(z) and z >= 0 for z in nums) or lateral <= 0:
        raise ValueError("Require finite nonnegative settings and a positive lateral duration")
    for body in (entrant, leader, follower):
        if body is not None and not (isfinite(body.dx) and isfinite(body.speed) and body.speed >= 0):
            raise ValueError("Invalid local observation")
    if entrant is None:
        raise ValueError("Require a visible entrant")
    end = prep + lateral
    lateral_start = end if terminal_only else prep
    lower = 0.
    upper = min(max_brake, max_speed_loss/prep, (receiver_speed-speed_floor)/prep) if prep else 0.
    tight_upper = "comfort_or_speed"

    def fail(reason):
        return Plan(False, 0., reason, receiver_speed, prep)

    if receiver_speed < speed_floor:
        return fail("comfort_or_speed")
    # Each row requires c + d*t + sign*b*q(t) >= 0.
    rows = [(entrant.dx-clearance, entrant.speed-receiver_speed, 1, lateral_start, "entrant_rear")]
    if leader is not None:
        front = leader.dx-entrant.dx-clearance
        relative = leader.speed-entrant.speed
        if min(front+relative*lateral_start, front+relative*end) < -1e-9:
            return fail("entrant_front")
        rows.append((leader.dx-following_clearance, leader.speed-receiver_speed, 1, 0., "receiver_front"))
    if follower is not None:
        rows.append((-follower.dx-following_clearance, receiver_speed-follower.speed, -1, 0., "receiver_rear"))
    for c, d, sign, start, label in rows:
        if start == 0 and (c < -1e-9 or (c == 0 and d < 0)):
            return fail(label)
        times = [start, end]
        if start <= prep:
            times.append(prep)
            # Before prep, extrema of (c+d*t)/(.5*t*t) at t=-2*c/d.
            if d and start < -2*c/d < prep:
                times.append(-2*c/d)
        for t in times:
            if t <= 0:
                continue
            q = .5*min(t, prep)**2 + prep*max(0., t-prep)
            if q == 0:
                if c+d*t < -1e-9:
                    return fail(label)
                continue
            bound = -(c+d*t)/(sign*q)
            if sign > 0:
                lower = max(lower, bound)
            elif bound < upper:
                upper, tight_upper = bound, label
    if lower > upper + 1e-9:
        return fail(tight_upper)
    return Plan(True, lower, "coast" if lower == 0 else "yield", receiver_speed, prep)


@dataclass(frozen=True)
class Window:
    wait: float
    merge_start: float
    plan: Plan


def windows(receiver_speed, entrant, remaining_time, leader=None, follower=None,
            *, step=.1, lateral=1., following_clearance=5.5, **bounds):
    """Enumerate all feasible wait and preparation intervals on the given grid.

    remaining_time is a locally estimated deadline for *finishing* the lateral
    maneuver. For a moving, coasting entrant it can be distance/speed. The
    continuous spacing check inside each grid choice is analytical.
    """
    if not all(isfinite(v) for v in (remaining_time, step, lateral)) or step <= 0 or lateral <= 0:
        raise ValueError("Require finite deadline and positive intervals")
    if ((leader is not None and leader.dx < following_clearance)
            or (follower is not None and -follower.dx < following_clearance)):
        return

    def coast(body, wait):
        return None if body is None else Body(body.dx+(body.speed-receiver_speed)*wait, body.speed)

    latest = floor((remaining_time-lateral+1e-9)/step)
    for wait_idx in range(latest+1):
        wait = wait_idx*step
        e, f, r = (coast(body, wait) for body in (entrant, leader, follower))
        for length in range(latest-wait_idx+1):
            p = plan_gap(receiver_speed, e, f, r, prep=length*step, lateral=lateral,
                         following_clearance=following_clearance, **bounds)
            if p.feasible:
                yield Window(wait, (wait_idx+length)*step, p)
