"""Exact offline reference for two arbitrary consecutive lane reallocations."""
import csv
from itertools import permutations, product
from math import lcm
from pathlib import Path
from random import Random

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

from two_transitions import cuts


def slots(counts):
    return tuple(lane for lane, n in enumerate(counts) for _ in range(n))


def optimum(a, b, c):
    if not (len(a) == len(b) == len(c)) or any(x < 0 for h in (a, b, c) for x in h):
        raise ValueError("Supply nonnegative populations on the same physically aligned lanes")
    k = sum(a)
    if sum(b) != k or sum(c) != k:
        raise ValueError("The same vehicles must reach each of the three sections")
    if not k:
        return 0, 0, 0
    ab, bc = cuts(a, b).cost, cuts(b, c).cost
    first, middle, last = map(slots, (a, b, c))
    aligned = [(abs(i-j), abs(j-l)) for i, j, l in zip(first, middle, last)]
    lo = max(max(max(d, e) for d, e in aligned), (ab+bc+k-1)//k)
    hi = max(d+e for d, e in aligned)
    # Every column counts vehicles using one specific (origin, middle, destination).
    choices = [t for t in product(range(len(a)), repeat=3) if a[t[0]] and b[t[1]] and c[t[2]]]
    i, j, last_idx = np.asarray(choices, dtype=int).T
    d, e = np.abs(i-j), np.abs(j-last_idx)
    burdens = d+e
    rows = [idx == lane for idx in (i, j, last_idx) for lane in range(len(a))]
    matrix = np.vstack([*rows, d, e])
    rhs = np.asarray([*a, *b, *c, ab, bc])

    def repeaters(radius):
        legal = burdens <= radius
        if not legal.any():
            return None
        mask = matrix[:, legal]
        cost = (burdens[legal] >= 2).astype(int)
        result = milp(cost, integrality=np.ones(len(cost)), bounds=Bounds(0, k),
                      constraints=LinearConstraint(mask, rhs, rhs), options={"mip_rel_gap": 0.0})
        if result.status == 2:
            return None
        if not result.success:
            raise RuntimeError(result.message)
        counts = np.rint(result.x).astype(int)
        value = int(counts @ cost)
        assert (mask @ counts == rhs).all() and (counts >= 0).all()
        assert abs(value - result.fun) < 1e-6
        return value

    while lo < hi:
        m = (lo + hi) // 2
        if repeaters(m) is None:
            lo = m + 1
        else:
            hi = m
    r = repeaters(lo)
    assert r is not None
    return ab+bc, lo, r


def brute(a, b, c):
    first = slots(a)
    best = None
    for middle, last in product(set(permutations(slots(b))), set(permutations(slots(c)))):
        loads = [abs(i-j)+abs(j-l) for i, j, l in zip(first, middle, last)]
        score = sum(loads), max(loads, default=0), sum(v >= 2 for v in loads)
        if best is None or score < best:
            best = score
    return best


def verify():
    rng = Random(120101)
    for _ in range(120):
        n, k = rng.randint(2, 6), rng.randint(1, 5)
        draws = [rng.choices(range(n), k=k) for _ in range(3)]
        hist = [tuple(draw.count(i) for i in range(n)) for draw in draws]
        assert brute(*hist) == optimum(*hist)
    output = []
    for m in range(2, 10):
        for n in range(1, m):
            k = lcm(m, n)
            a = (k//m,) * m
            b = (k//n,) * n + (0,) * (m-n)
            total, maximum, repeated = optimum(a, b, a)
            assert total == k*(m-n)
            forced_still = max(0, 2*(k//m)-k//n)
            still_bound = (total + k-forced_still-1) // (k-forced_still)
            parity_bound = m-n + int(m % 2 == 1 and (m-n) % 2 == 1)
            assert maximum >= max(still_bound, parity_bound)
            if n == m-1:
                assert repeated == k//(m*n) * ((m-1)**2//4)
            output.append(dict(M=m, N=n, vehicles=k, single_stage_cost=total//2,
                               single_stage_min_max=m-n, round_trip_cost=total,
                               compulsory_stationary_at_lane_zero=forced_still,
                               stationary_lower_bound=still_bound, parity_lower_bound=parity_bound,
                               round_trip_optimal_max=maximum, repeaters_at_optimal_max=repeated))
    with Path(__file__).with_suffix(".csv").open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, output[0])
        writer.writeheader()
        writer.writerows(output)
    print(len(output), "uniform road pairs and 120 independent exhaustive three-section checks")


if __name__ == "__main__":
    verify()
