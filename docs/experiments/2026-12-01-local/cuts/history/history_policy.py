"""History-sensitive slot fitting from uninterrupted, anonymous physical sightings."""
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from math import floor

from lane_assignment import _cut_geometry, _grid, _integer_assignment, solve_lanes_with_history
import policy


def physical_lane(car, previous=None):
    z = car.y / policy.r.LANE_WIDTH
    return (car.lane if previous is None else previous) if abs(z-round(z)) < 1e-6 else floor(z)


@dataclass
class Seen:
    x: float
    y: float
    v: float
    vy: float
    lane: int
    burden: int


class ContinuousSight:
    def __init__(self):
        self.last = {}
        self.time = None
        self.serial = 0
        self.forgotten = self.ambiguous = self.seen_crossings = 0

    def observe(self, ego, peers):
        # Discard sensor track tokens. Prediction is only across consecutive frames.
        dt = 0 if self.time is None else ego.time-self.time
        old = self.last if 0 < dt <= .100001 else {}
        peers = sorted(peers, key=lambda c: (c.x, c.y, c.speed, c.vy))
        candidates = [
            [i for i, last in old.items() if i != 0
             and abs(last.x + dt*last.v - car.x) <= .55
             and abs(last.y + dt*last.vy - car.y) <= .55]
            for car in peers
        ]
        incoming = {}
        for links in candidates:
            for i in links:
                incoming[i] = incoming.get(i, 0)+1
        current = {}
        def record(i, car):
            previous = old.get(i)
            lane = physical_lane(car, None if previous is None else previous.lane)
            d = abs(lane-previous.lane) if previous is not None else 0
            self.seen_crossings += d
            current[i] = Seen(car.x, car.y, car.speed, car.vy, lane,
                              (previous.burden if previous is not None else 0)+d)
            return replace(car, track=i)
        own_car = record(0, ego)
        observed = []
        for car, links in zip(peers, candidates):
            if len(links)==1 and incoming[links[0]]==1:
                i = links[0]
            else:
                self.ambiguous += int(bool(links))
                self.serial += 1
                i = self.serial
            observed.append(record(i, car))
        self.forgotten += len(self.last.keys()-current.keys())
        self.time, self.last = ego.time, current
        return own_car, tuple(observed)


def fit_history(sources, positions, quotas, spacing, history):
    two_lane_template = len(quotas) == 2
    quotas = quotas + (0,)*max(0, max(sources)+1-len(quotas))
    n = len(sources)
    lower = solve_lanes_with_history(sources, quotas, history)
    _, potential = _cut_geometry(sources, quotas)
    lanes = tuple(k for k, q in enumerate(quotas) for _ in range(q))
    x = tuple(map(Fraction, positions))
    ux, _ = _grid(x)

    def fit(phase):
        offsets = tuple(i+.5*((k+phase)%2) for k,q in enumerate(quotas) for i in range(q))
        center = (sum(positions)+spacing*sum(offsets))/n
        y = tuple(Fraction(center-spacing*h) for h in offsets)
        uy, _ = _grid(y)
        peak = max(ux)*max(uy)
        penalty = n*peak+1
        forbidden = n*(penalty+peak)+1
        costs = []
        for i, a in enumerate(sources):
            row = []
            for j, b in enumerate(lanes):
                d = abs(a-b)
                ok = potential[b]-potential[a] == d and history[i]+d <= lower.maximum
                row.append(penalty*(history[i]+d>=2) + peak-ux[i]*uy[j] if ok else forbidden)
            costs.append(row)
        cols = _integer_assignment(costs, forbidden)
        dest = tuple(lanes[j] for j in cols)
        assert sum(h+abs(a-b)>=2 for h,a,b in zip(history,sources,dest)) == lower.repeaters
        objective = sum((a-y[j])**2 for a,j in zip(x,cols))
        return objective, dest, tuple(offsets[j] for j in cols)

    # The corridor fits both phases on a two-open-lane target, even when a
    # closing origin requires an additional zero quota in the aligned vector.
    options = [fit(0)]
    if two_lane_template:
        options.append(fit(1))
    return min(options, key=lambda option: option[0])[1:]


class Memory(policy.Own):
    def __init__(self):
        super().__init__()
        self.sight = ContinuousSight()
        self.anchors = {}
        self.fit_cache = lru_cache(maxsize=64)(fit_history)
        self.fit_records = []

    def command(self, ego, peers, road):
        return policy.matched(ego, peers, self, road, geometry=True, fit_slots=self.fit)

    def fit(self, sources, positions, quotas, spacing):
        ordered = sorted(self.origins, key=lambda i: (-self.origins[i][1], *self.origins[i][2:]))
        assert tuple(self.origins[i][0] for i in ordered) == sources
        # The original controller replaces an origin tuple when it begins a
        # new fit or encounters a new continuously visible member. Snapshot
        # burden at that same instant to avoid counting a planned crossing twice.
        anchors = {}
        for i in ordered:
            origin = self.origins[i]
            previous = self.anchors.get(i)
            anchors[i] = previous if previous and previous[0] is origin else (origin,self.sight.last[i].burden)
        changed = any(self.anchors.get(i) is not anchors[i] for i in ordered)
        self.anchors = anchors
        history = tuple(anchors[i][1] for i in ordered)
        # With zero history call exactly the comparator used in the frozen run.
        if any(history):
            dest, offsets = self.fit_cache(sources, positions, quotas, spacing, history)
        else:
            dest, offsets = policy.geometric_assignment(sources, positions, quotas, spacing)
        if changed:
            self.fit_records.append(dict(t=self.sight.time, sources=sources, targets=dest,
                                         quotas=quotas, history=history, own_row=ordered.index(0)))
        return dest, offsets


def decide(ego, peers, own, road, *, use_gap=False, geometry=True):
    ego, peers = own.sight.observe(ego, peers)
    return own.command(ego, peers, road)
