from fractions import Fraction
from itertools import permutations
from random import Random
import unittest

import trial  # configures the same read-only imports as the road entry point
from history_policy import ContinuousSight, fit_history, policy


class HistoryChecks(unittest.TestCase):
    @staticmethod
    def car(token, t, x, y):
        return policy.r.Vehicle(token, x, y, 10, int(y//3.3), 1, 0, t)

    def test_tokens_do_not_establish_identity(self):
        tracks = ContinuousSight()
        c = self.car
        first = tracks.observe(c(70, 1, 0, 1.65), (c(11, 1, 9, 3.29),))[1][0]
        second = tracks.observe(c(3, 1.1, 1, 1.65), (c(99, 1.1, 10, 3.39),))[1][0]
        self.assertEqual(first.track, second.track)
        self.assertEqual(tracks.last[second.track].burden, 1)
        tracks.observe(c(70, 1.2, 2, 1.65), ())
        third = tracks.observe(c(70, 1.3, 3, 1.65), (c(99, 1.3, 12, 3.49),))[1][0]
        self.assertNotEqual(second.track, third.track)
        self.assertEqual(tracks.last[third.track].burden, 0)

    def test_ambiguous_contact_forks_into_new_observations(self):
        tracks = ContinuousSight()
        c = self.car
        a = tracks.observe(c(0, 1, 0, 1.65), (c(2, 1, 9, 4), c(3, 1, 9.1, 4)))[1]
        b = tracks.observe(c(0, 1.1, 1, 1.65), (c(2, 1.1, 10, 4), c(3, 1.1, 10.1, 4)))[1]
        self.assertFalse({car.track for car in a} & {car.track for car in b})
        self.assertEqual(tracks.ambiguous, 2)

    def test_history_geometry_full_cost(self):
        rng = Random(120126)
        for _ in range(120):
            count = rng.randrange(2, 6)
            nlanes = rng.choice([2, 3])
            q = tuple(policy.balanced(count, nlanes))
            origins = tuple(rng.randrange(3) for _ in range(count))
            x = tuple(rng.randrange(-80, 81) for _ in range(count))
            history = tuple(rng.randrange(4) for _ in range(count))
            goal = tuple(lane for lane,n in enumerate(q) for _ in range(n))
            d = 24
            def score(dest, offsets):
                center = (sum(x)+d*sum(offsets))/count
                diff = tuple(abs(a-b) for a,b in zip(origins,dest))
                burdens = tuple(a+b for a,b in zip(diff,history))
                j = sum((Fraction(pos)-Fraction(center-k*d))**2 for pos,k in zip(x,offsets))
                return sum(diff), max(burdens), sum(b>=2 for b in burdens), j
            true = []
            for phase in range(2 if nlanes==2 else 1):
                offsets = tuple(j+.5*((lane+phase)%2) for lane,tot in enumerate(q) for j in range(tot))
                for ix in permutations(range(count)):
                    true.append(score(tuple(goal[i] for i in ix), tuple(offsets[i] for i in ix)))
            selected = fit_history(origins, x, q, d, history)
            self.assertEqual(score(*selected), min(true))


if __name__ == '__main__':
    unittest.main()
