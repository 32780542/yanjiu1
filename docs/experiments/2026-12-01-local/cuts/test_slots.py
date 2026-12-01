"""Independent permutation checks for geometric tie-breaking and first actions."""
from fractions import Fraction
from itertools import permutations
from math import inf
from random import Random
import unittest

from lane_assignment import solve_slots


def direction(a, b):
    return (b > a) - (b < a)


class SlotOracle(unittest.TestCase):
    def check_case(self, source, x, lanes, y, ego):
        sample = []
        for order in permutations(range(len(x))):
            d = [abs(a-lanes[j]) for a, j in zip(source, order)]
            cost = sum((Fraction(a)-Fraction(y[j]))**2 for a, j in zip(x, order))
            score = sum(d), max(d, default=0), sum(k >= 2 for k in d), cost
            sample.append((score, direction(source[ego], lanes[order[ego]])))
        optimum = min(score for score, _ in sample)
        solved = solve_slots(source, x, lanes, y, ego_index=ego)
        actual = sum((Fraction(a)-Fraction(y[j]))**2 for a, j in zip(x, solved.slot_indices))
        self.assertEqual(optimum, (solved.total, solved.maximum, solved.repeaters, actual))
        self.assertEqual(tuple(lanes[j] for j in solved.slot_indices), solved.target_lanes)
        self.assertEqual(float(actual), solved.squared_displacement)
        other = [score[3] for score, move in sample if score[:3] == optimum[:3]
                 and move != direction(source[ego], solved.target_lanes[ego])]
        gap = min(other)-optimum[3] if other else inf
        self.assertEqual(float(gap), solved.action_gap)
        return solved

    def test_random_inputs(self):
        rng = Random(20261201)
        for n in range(1, 7):
            for _ in range(12):
                self.check_case([rng.randrange(5) for _ in range(n)],
                                [rng.choice([0.1, -0.3, 0, 0.25, 1, 1.5]) for _ in range(n)],
                                [rng.randrange(5) for _ in range(n)],
                                [rng.randrange(-4, 5)/3 for _ in range(n)], rng.randrange(n))

    def test_float_tie_and_observable_reflection(self):
        a = self.check_case((0, 0), (0, 0), (0, 1), (0, 2), 0)
        self.assertEqual(a.action_gap, 0)
        b = self.check_case((0, 0), (0, 1), (0, 1), (0, 2), 0)
        self.assertEqual(b.action_gap, 4)
        c = self.check_case((0, 0), (1, 0), (0, 1), (0, 2), 1)
        self.assertEqual(b.target_lanes, tuple(reversed(c.target_lanes)))

    def test_sub_ulp_squared_cost_gap(self):
        base = 2.0**48
        result = self.check_case((0, 0, 1), (0.0, 2.0**-30, base),
                                 (0, 1, 2), (0.0, 2.0**-28, 0.0), 0)
        self.assertEqual(result.action_gap, 2.0**-57)

    def test_bottleneck_three(self):
        self.check_case((0, 0, 1), (5.1, 10.0, 14.0), (2, 3, 3), (-1.0, 2.0, 6.0), 1)


if __name__ == "__main__":
    unittest.main()
