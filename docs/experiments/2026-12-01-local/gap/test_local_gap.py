import random
import unittest

from local_gap import Body, plan_gap, windows


class EnvelopeTest(unittest.TestCase):
    def test_analytic_minimum(self):
        p = plan_gap(20, Body(3, 20))
        self.assertTrue(p.feasible)
        self.assertAlmostEqual(p.brake, 5 / 4.5)
        self.assertAlmostEqual(p.speed_at(4), 20 - 3 * p.brake)

    def test_terminal_overpromise(self):
        self.assertFalse(plan_gap(20, Body(0, 20)).feasible)
        self.assertTrue(plan_gap(20, Body(0, 20), terminal_only=True).feasible)

    def test_coupled_sides(self):
        self.assertFalse(plan_gap(20, Body(3, 20), follower=Body(-10, 20)).feasible)
        self.assertFalse(plan_gap(20, Body(3, 20), leader=Body(15, 18)).feasible)
        self.assertFalse(plan_gap(2, Body(3, 2)).feasible)

    def test_zero_preparation_and_wait_bounds(self):
        self.assertTrue(plan_gap(18, Body(9,18), prep=0).feasible)
        self.assertFalse(plan_gap(18, Body(8,17), prep=0).feasible)
        self.assertFalse(list(windows(18, Body(3,18), 3)))
        ws = list(windows(18, Body(3,18), 4))
        self.assertAlmostEqual(min(w.merge_start for w in ws), 2.3)
        self.assertAlmostEqual(max(w.wait for w in ws), .7)
        self.assertFalse(list(windows(18, Body(3,18), 8, follower=Body(-5,17))))

    def test_analytic_bounds_against_dense_rollout(self):
        rand = random.Random(792)
        for _ in range(120):
            v = rand.uniform(2, 30)
            entrant = Body(rand.uniform(-2, 12), v + rand.uniform(-1, 1))
            leader = Body(rand.uniform(18, 45), v + rand.uniform(-3, 1))
            follower = Body(rand.uniform(-32, -6), v + rand.uniform(-2, 2))
            p = plan_gap(v, entrant, leader, follower)
            def clears(b):
                for j in range(201):
                    t = j / 50
                    q = .5 * min(t, 3) ** 2 + 3 * max(0, t-3)
                    x = v*t - b*q
                    e = entrant.dx + entrant.speed*t
                    f = leader.dx + leader.speed*t
                    r = follower.dx + follower.speed*t
                    if min(f-x, x-r) < 5.5-1e-8 or (t >= 3 and min(e-x, f-e) < 8-1e-8):
                        return False
                return True
            if p.feasible:
                self.assertTrue(clears(p.brake))
            else:
                cap = min(1.5, v/3)
                self.assertFalse(any(clears(cap*k/50) for k in range(51)))


if __name__ == "__main__":
    unittest.main()
