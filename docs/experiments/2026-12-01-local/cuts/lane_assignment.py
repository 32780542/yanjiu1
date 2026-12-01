"""One observer's static allocation on a line of physically aligned lane centres."""
from dataclasses import dataclass
from fractions import Fraction
from functools import lru_cache
from math import gcd, inf, lcm
from operator import index

from scipy.optimize import linear_sum_assignment


@dataclass(frozen=True)
class LanePlan:
    target_lanes: tuple[int, ...]
    stage_crossings: tuple[int, ...]
    burdens: tuple[int, ...]
    cut_flows: tuple[int, ...]

    @property
    def total(self):
        return sum(self.stage_crossings)

    @property
    def maximum(self):
        return max(self.burdens, default=0)

    @property
    def repeaters(self):
        return sum(burden >= 2 for burden in self.burdens)


def _checked(source_lanes, target_counts, past):
    source = tuple(map(index, source_lanes))
    counts = tuple(map(index, target_counts))
    history = (0,) * len(source) if past is None else tuple(map(index, past))
    if not counts or min(counts) < 0 or sum(counts) != len(source):
        raise ValueError("target_counts must be nonnegative and cover the observation")
    if any(not 0 <= lane < len(counts) for lane in source):
        raise ValueError("source lane outside the physically aligned lane array")
    if len(history) != len(source) or any(h < 0 for h in history):
        raise ValueError("one nonnegative observed crossing count per row required")
    return source, counts, history


def _cut_geometry(source, counts):
    population = [0] * len(counts)
    for lane in source:
        population[lane] += 1
    flow = 0
    cuts = []
    potential = [0]
    for current, target in zip(population[:-1], counts[:-1]):
        flow += current - target
        cuts.append(flow)
        potential.append(potential[-1] + (flow > 0) - (flow < 0))
    return tuple(cuts), potential


def _match(costs):
    try:
        _, cols = linear_sum_assignment(costs)
    except ValueError as error:
        if "infeasible" in str(error):
            return None
        raise
    return cols


@lru_cache(maxsize=2048)
def _solve(source, counts, history):
    cuts, potential = _cut_geometry(source, counts)
    if not source:
        return LanePlan((), (), (), cuts)
    slots = tuple(lane for lane, count in enumerate(counts) for _ in range(count))
    # An edge may cross each cut only along its nonzero net flow.
    burdens = [
        [h + abs(b-a) if potential[b]-potential[a] == abs(b-a) else None for b in slots]
        for a, h in zip(source, history)
    ]

    def costs_at(radius):
        return [[int(b >= 2) if b is not None and b <= radius else inf for b in row]
                for row in burdens]

    if len(set(history)) == 1:
        radius = history[0] + max(abs(a-b) for a, b in zip(sorted(source), slots))
    else:
        levels = sorted({b for row in burdens for b in row if b is not None})
        lo, hi = 0, len(levels) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if _match(costs_at(levels[mid])) is None:
                lo = mid + 1
            else:
                hi = mid
        radius = levels[lo]
    cols = _match(costs_at(radius))
    if cols is None:
        raise RuntimeError("monotone matching should witness feasibility")
    assigned = tuple(slots[col] for col in cols)
    travel = tuple(abs(b-a) for a, b in zip(source, assigned))
    cumulative = tuple(h + d for h, d in zip(history, travel))
    return LanePlan(assigned, travel, cumulative, cuts)


def solve_lanes(source_lanes, target_counts):
    """Minimize (total crossings, largest individual count, number crossing >=2).

    source_lanes is one observer's ordered anonymous view including ego.
    target_counts includes zero for any disappearing/new lane on the same
    physical coordinate axis. A coordinate index is not a simulation edge ID.
    The returned target tuple is in the input row order. Equally optimal rows
    can be distinguished by observable position; no vehicle ID is required.
    """
    return _solve(*_checked(source_lanes, target_counts, None))


def solve_lanes_with_history(source_lanes, target_counts, observed_crossings):
    """Minimize additional total, then maximum and repeaters after adding history.

    Counts describe observed crossings only. For censored tracks the resulting
    burdens are relative to that observer's recording interval.
    """
    return _solve(*_checked(source_lanes, target_counts, observed_crossings))


def optimal_targets_for(source_lanes, target_counts, ego_index):
    """All optimal destination lanes of one row, without assuming a tie-break."""
    source, counts, _ = _checked(source_lanes, target_counts, None)
    ego = index(ego_index)
    if not 0 <= ego < len(source):
        raise ValueError("ego_index outside observation")
    plan = solve_lanes(source, counts)
    _, potential = _cut_geometry(source, counts)
    slots = tuple(lane for lane, count in enumerate(counts) for _ in range(count))
    optimum = []
    for candidate, count in enumerate(counts):
        if count == 0:
            continue
        costs = []
        for i, a in enumerate(source):
            row = []
            for b in slots:
                d = abs(b-a)
                allowed = (potential[b]-potential[a] == d and d <= plan.maximum
                           and (i != ego or b == candidate))
                row.append(int(d >= 2) if allowed else inf)
            costs.append(row)
        cols = _match(costs)
        if cols is not None and sum(costs[i][j] for i, j in enumerate(cols)) == plan.repeaters:
            optimum.append(candidate)
    return tuple(optimum)


@dataclass(frozen=True)
class SlotPlan(LanePlan):
    slot_indices: tuple[int, ...]
    squared_displacement_exact: Fraction
    action_gap_exact: Fraction | float | None

    @property
    def squared_displacement(self):
        return float(self.squared_displacement_exact)

    @property
    def action_gap(self):
        return None if self.action_gap_exact is None else float(self.action_gap_exact)


def _grid(values):
    """Return nonnegative grid indices and the exact physical length of one unit."""
    denominator = lcm(*(v.denominator for v in values))
    raw = [v.numerator * (denominator // v.denominator) for v in values]
    origin = min(raw)
    offsets = [u - origin for u in raw]
    unit = gcd(*offsets) or 1
    return [u // unit for u in offsets], Fraction(unit, denominator)


def _integer_assignment(cost, forbidden):
    """Shortest augmenting paths on a square integer matrix (1-based potentials)."""
    n = len(cost)
    row_potential = [0] * (n+1)
    col_potential = [0] * (n+1)
    matching = [0] * (n+1)
    predecessor = [0] * (n+1)
    for row in range(1, n+1):
        matching[0] = row
        slack = [None] * (n+1)
        reached = [False] * (n+1)
        col = 0
        while True:
            reached[col] = True
            i = matching[col]
            delta = None
            for j in range(1, n+1):
                if reached[j]:
                    continue
                reduced = cost[i-1][j-1] - row_potential[i] - col_potential[j]
                if slack[j] is None or reduced < slack[j]:
                    slack[j], predecessor[j] = reduced, col
                if delta is None or slack[j] < delta:
                    delta, next_col = slack[j], j
            for j in range(n+1):
                if reached[j]:
                    row_potential[matching[j]] += delta
                    col_potential[j] -= delta
                elif slack[j] is not None:
                    slack[j] -= delta
            col = next_col
            if matching[col] == 0:
                break
        while col:
            previous = predecessor[col]
            matching[col] = matching[previous]
            col = previous
    assigned = [0] * n
    for j in range(1, n+1):
        assigned[matching[j]-1] = j-1
    if any(cost[i][j] == forbidden for i, j in enumerate(assigned)):
        return None
    return tuple(assigned)


def solve_slots(source_lanes, source_x, slot_lanes, slot_x, *, ego_index=None):
    """Exactly minimize (total, maximum, repeaters, squared longitudinal travel).

    x coordinates in metres must share one origin. slot_indices point into the
    caller's slot arrays. With ego_index set, action_gap compares alternate
    first lateral directions within the same optimum of the first three terms.
    Zero means tied actions. Infinity means all such matches use the same first
    direction. Exact squared-metre values are also exposed as Fractions.
    """
    source = tuple(map(index, source_lanes))
    slots = tuple(map(index, slot_lanes))
    x, y = tuple(map(Fraction, source_x)), tuple(map(Fraction, slot_x))
    n = len(source)
    if not len(slots) == len(x) == len(y) == n or any(lane < 0 for lane in (*source, *slots)):
        raise ValueError("one source and target coordinate per row, nonnegative lane labels")
    ego = None if ego_index is None else index(ego_index)
    if ego is not None and not 0 <= ego < n:
        raise ValueError("ego_index outside observation")
    if not n:
        return SlotPlan((), (), (), (), (), Fraction(), None)
    lane_count = max(*source, *slots) + 1
    counts = tuple(slots.count(lane) for lane in range(lane_count))
    cuts, potential = _cut_geometry(source, counts)
    radius = max(abs(a-b) for a, b in zip(sorted(source), sorted(slots)))
    ux, step_x = _grid(x)
    uy, step_y = _grid(y)
    # Minimizing squared distance is equivalent to maximizing sum(x_i*y_j).
    # Subtract shifted integer products from a constant to get nonnegative costs.
    peak = max(ux) * max(uy)
    repeat_weight = n * peak + 1
    forbidden = n * (repeat_weight + peak) + 1
    cost = []
    for i, a in enumerate(source):
        row = []
        for j, b in enumerate(slots):
            distance = abs(b-a)
            allowed = potential[b] - potential[a] == distance and distance <= radius
            long_cost = peak - ux[i] * uy[j]
            row.append(repeat_weight * (distance >= 2) + long_cost if allowed else forbidden)
        cost.append(row)
    best = _integer_assignment(cost, forbidden)
    if best is None:
        raise RuntimeError("sorted matching should witness feasibility")
    target = tuple(slots[j] for j in best)
    travel = tuple(abs(a-b) for a, b in zip(source, target))
    objective = sum(((x[i] - y[j])**2 for i, j in enumerate(best)), Fraction())
    gap = None
    if ego is not None:
        origin = source[ego]
        first = (target[ego] > origin) - (target[ego] < origin)
        alternate_cost = list(cost)
        alternate_cost[ego] = [
            forbidden if (b > origin) - (b < origin) == first else c
            for b, c in zip(slots, cost[ego])
        ]
        alternative = _integer_assignment(alternate_cost, forbidden)
        gap = inf
        if alternative is not None:
            extra = sum(cost[i][j]-cost[i][k] for i, (j, k) in enumerate(zip(alternative, best)))
            repeats = sum(abs(source[i]-slots[j]) >= 2 for i, j in enumerate(alternative))
            if repeats == sum(d >= 2 for d in travel):
                gap = 2 * extra * step_x * step_y
    return SlotPlan(target, travel, travel, cuts, best, objective, gap)
