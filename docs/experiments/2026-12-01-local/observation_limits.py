"""Enumerate two indistinguishable lane-drop worlds; check a separate gap example."""
from itertools import combinations
from math import isclose


def best_actions(lanes):
    """Six cars, three slots on each retained lane. Ego is first in the input."""
    outcomes = []
    for left in combinations(range(6), 3):
        targets = tuple(int(i not in left) for i in range(6))
        moves = [abs(s - t) for s, t in zip(lanes, targets)]
        outcomes.append(((sum(moves), max(moves), sum(d >= 2 for d in moves)), targets))
    optimum = min(cost for cost, _ in outcomes)
    winners = [t for c, t in outcomes if c == optimum]
    return optimum, {t[0] for t in winners}, len(winners)


if __name__ == "__main__":
    x = (0, -30, -60, -90, -120, -150)
    expected = (0, 1)
    worlds = [(1, 0, 0, 2, hidden, 2) for hidden in (2, 0)]
    views = [tuple((s, lane) for s, lane in zip(x, world) if -100 <= s <= 200) for world in worlds]
    assert views[0] == views[1]
    for world, action in zip(worlds, expected):
        optimum, actions, count = best_actions(world)
        assert actions == {action}
        print(f"{world}: optimum={optimum}, ego={action}, optimal lane assignments={count}")
    # Identical initial 12 m front-reference gap at equal speeds. Even maximum
    # receiver braking from the first instant does not suffice in world B.
    largest_gap = 12 + .5 * (2 - 3) * 3**2
    assert isclose(largest_gap, 7.5) and largest_gap < 8 <= 12
    print("Coasting neighbor: 12 m with no action. Braking neighbor: at most", largest_gap, "m at 3 s.")
