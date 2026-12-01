"""Independent integer three-marginal transport verification of two consecutive lane changes."""
from dataclasses import dataclass
from itertools import product
from math import inf
from pathlib import Path
from random import Random
import csv

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import csc_matrix


@dataclass(frozen=True)
class Stage:
    cost: int
    arrivals: tuple
    departures: tuple


def cuts(source, target):
    balances = [0]
    for a, b in zip(source, target, strict=True):
        balances.append(balances[-1] + a - b)
    assert balances[-1] == 0
    arrival = tuple(max(0, left) + max(0, -right) for left, right in zip(balances, balances[1:]))
    departure = tuple(max(0, -left) + max(0, right) for left, right in zip(balances, balances[1:]))
    return Stage(sum(map(abs, balances)), arrival, departure)


def overlap_bound(first, middle, last):
    s, t = cuts(first, middle), cuts(middle, last)
    if any(d > cap for d, cap in zip(s.departures, first)) or any(
            d > cap for d, cap in zip(t.departures, middle)):
        raise ValueError("The optimal boundary flows cannot be made with one hop per stage.")
    return sum(max(0, i + o - cap) for i, o, cap in zip(s.arrivals, t.departures, middle))


def integer_oracle(first, middle, last, one_hop):
    """Counts for each possible (origin,middle,end) triple; no boundary-flow pruning."""
    n = len(first)
    triples = [(a, b, c) for a, b, c in product(range(n), repeat=3)
               if first[a] and middle[b] and last[c]
               and (not one_hop or max(abs(a-b), abs(c-b)) <= 1)
               and abs(a-b) + abs(c-b) <= 2]
    # Fixed marginal counts plus the two independent minimum-cost equalities.
    rhs = list(first) + list(middle) + list(last) + [cuts(first, middle).cost, cuts(middle, last).cost]
    rows, cols, data, objective = [], [], [], []
    for j, (a, b, c) in enumerate(triples):
        u, v = abs(a-b), abs(c-b)
        for row, value in ((a, 1), (n+b, 1), (2*n+c, 1), (3*n, u), (3*n+1, v)):
            if value:
                rows.append(row)
                cols.append(j)
                data.append(value)
        objective.append(int(u + v >= 2))
    matrix = csc_matrix((data, (rows, cols)), shape=(len(rhs), len(triples)))
    sol = milp(objective, integrality=np.ones(len(triples)), bounds=Bounds(0, inf),
               constraints=LinearConstraint(matrix, rhs, rhs), options={"mip_rel_gap": 0.0})
    if not sol.success:
        raise RuntimeError(sol.message)
    count = np.rint(sol.x).astype(int)
    assert np.max(np.abs(sol.x - count)) < 1e-6
    assert list(matrix @ count) == rhs and abs(np.dot(count, objective) - sol.fun) < 1e-6
    return int(np.dot(count, objective))


def population(lanes, indices):
    return tuple(indices.count(i) for i in range(lanes))


def main():
    result = []
    for lanes in range(2, 17):
        for h in (1, 2):
            first = ((lanes - 1) * h,) * lanes
            middle = (lanes * h,) * (lanes - 1) + (0,)
            tight = overlap_bound(first, middle, first)
            assert tight == h * ((lanes - 1)**2 // 4)
            restricted = integer_oracle(first, middle, first, True)
            relaxed = integer_oracle(first, middle, first, False)
            assert tight == restricted
            result.append(dict(lanes=lanes, vehicles=sum(first), total=2 * cuts(first, middle).cost,
                               closed_form=tight, milp_one_step=restricted, milp_allow_two=relaxed))
    out = Path(__file__).with_name("two_transitions.csv")
    with out.open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, result[0])
        writer.writeheader()
        writer.writerows(result)
    rng = Random(120101)
    differences = []
    for _ in range(500):
        lanes, size = rng.randint(2, 6), rng.randint(2, 15)
        a = [rng.randrange(lanes) for _ in range(size)]
        def step(src):
            return [rng.randrange(max(0, i-1), min(lanes, i+2)) for i in src]
        b = step(a)
        c = step(b)
        three = tuple(population(lanes, ids) for ids in (a, b, c))
        tight = overlap_bound(*three)
        assert tight == integer_oracle(*three, True)
        relaxed = integer_oracle(*three, False)
        if relaxed != tight:
            differences.append((three, tight, relaxed))
    print("Balanced instances:", len(result), "random instances:", 500,
          "relaxed differences:", len(differences), "example:", differences[:1])


if __name__ == "__main__":
    main()
