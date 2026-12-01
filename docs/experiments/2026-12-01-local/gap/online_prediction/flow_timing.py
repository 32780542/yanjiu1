"""Use the same local receiver in the continuous 3-to-2-to-3 formation scenario."""

import argparse
import importlib.util
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
from physical_timing import earliest_plan
from local_gap import Body, plan_gap

# Both research runners are named run.py; load the reception observer by path.
study = HERE.parent / "open_flow_reception"
sys.path.insert(0, str(study))
spec = importlib.util.spec_from_file_location("reception_runner", study / "run.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
rules = runner.policy.r


def local_receiver(solve):
    def receive(ego, rows, group, target, own):
        if ego.time < own.gap_until:
            elapsed = min(own.preparation, ego.time + .1 - own.gap_start)
            return max(0., own.gap_initial_speed - own.gap_brake * elapsed), "gap_hold"

        candidates = [c for c in group if c is not ego and abs(c.lane - ego.lane) == 1
                      and target[c.track] == ego.lane and 0 <= c.x - ego.x <= 25.]
        if not candidates or target[ego.track] != ego.lane:
            return rules.MAX_SPEED, ""
        entrant = min(candidates, key=lambda c: (c.x, c.y, c.speed))
        on_lane = [c for c in rows if rules._occupies(c, ego.lane, 0.)]
        lead = min((c for c in on_lane if c.x > ego.x), key=lambda c: c.x, default=None)
        rear = max((c for c in on_lane if c.x < ego.x), key=lambda c: c.x, default=None)

        def relative(c):
            return Body(c.x - ego.x, c.speed) if c is not None else None

        plan = solve(ego.speed, relative(entrant), relative(lead), relative(rear))
        if not plan.feasible or plan.brake < .01:
            return rules.MAX_SPEED, "gap_" + plan.reason
        own.preparation = plan.prep
        own.gap_start, own.gap_until = ego.time, ego.time + (plan.prep + 1.)
        own.gap_initial_speed, own.gap_brake = ego.speed, plan.brake
        return max(0., ego.speed - .1 * plan.brake), "gap_start"

    return receive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("flow", type=int)
    parser.add_argument("seed", type=int)
    parser.add_argument("--fixed", action="store_true")
    args = parser.parse_args()
    for part in ("cases", "work"):
        (args.folder / part).mkdir(parents=True, exist_ok=True)
    solver = plan_gap if args.fixed else earliest_plan
    with patch.object(runner.policy, "receiving_speed", local_receiver(solver)):
        runner.worker(args.folder.resolve(), args.flow, args.seed)
