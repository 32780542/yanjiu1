"""Exhaustively check small anonymous problems by listing physical lane labels."""
import csv
from functools import lru_cache
from itertools import combinations_with_replacement, product
import json
from pathlib import Path

from lane_assignment import optimal_targets_for, solve_lanes, solve_lanes_with_history


def counts(rows, lanes):
    return tuple(rows.count(lane) for lane in range(lanes))


def metrics(source, assigned, history):
    steps = tuple(abs(a-b) for a, b in zip(source, assigned))
    loads = tuple(h+d for h, d in zip(history, steps))
    return sum(steps), max(loads, default=0), sum(b >= 2 for b in loads)


def plan_score(plan):
    return plan.total, plan.maximum, plan.repeaters


def exhaustive_row(lanes, n, with_history=False):
    # This oracle does not use cuts, a radius test, or a matching package.
    targets = tuple((dest, counts(dest, lanes)) for dest in product(range(lanes), repeat=n))
    history_set = tuple(product(range(3), repeat=n)) if with_history else ((0,) * n,)
    result = dict(lanes=lanes, cars=n, history=int(with_history), assignments_scored=0,
                  cases=0, multiple_boundary_cases=0, sorted_worse=0, ego_sets=0)
    for source in combinations_with_replacement(range(lanes), n):
        for history in history_set:
            expected = {}
            choices = {}
            check_ego = not with_history and n <= 4
            for dest, profile in targets:
                score = metrics(source, dest, history)
                result["assignments_scored"] += 1
                old = expected.get(profile)
                if old is None or score < old:
                    expected[profile] = score
                    if check_ego:
                        choices[profile] = [{lane} for lane in dest]
                elif check_ego and score == old:
                    for allowed, lane in zip(choices[profile], dest):
                        allowed.add(lane)
            for profile, score in expected.items():
                plan = solve_lanes_with_history(source, profile, history)
                assert counts(plan.target_lanes, lanes) == profile
                assert plan_score(plan) == score == metrics(source, plan.target_lanes, history)
                assert plan.total == sum(map(abs, plan.cut_flows))
                result["cases"] += 1
                result["multiple_boundary_cases"] += int(not with_history and score[1] > 1)
                ordered = tuple(k for k, freq in enumerate(profile) for _ in range(freq))
                result["sorted_worse"] += metrics(source, ordered, history) > score
                if check_ego:
                    for i, allowed in enumerate(choices[profile]):
                        assert set(optimal_targets_for(source, profile, i)) == allowed
                        result["ego_sets"] += 1
    return result


def corridor(source, profiles):
    # Enumerate all possible stage destinations for the same trace rows.
    destinations = [tuple(dest for dest in product(range(len(profile)), repeat=len(source))
                          if counts(dest, len(profile)) == profile) for profile in profiles]
    trip_best = None
    attained = set()
    greedy_best = None
    greedy_worst = None
    trips_scored = 0
    witness = None
    for stages in product(*destinations):
        trips_scored += 1
        travel = [0] * len(source)
        current = source
        stage_optimal = True
        for dest, profile in zip(stages, profiles):
            steps = tuple(abs(a-b) for a, b in zip(current, dest))
            travel = [a+b for a, b in zip(travel, steps)]
            # Only the *comparison* against the single-stage estimator uses it.
            single_score = sum(steps), max(steps), sum(d >= 2 for d in steps)
            if stage_optimal and single_score != stage_score(profile, current):
                stage_optimal = False
            current = dest
        trip_score = sum(travel), max(travel), sum(d >= 2 for d in travel)
        if trip_best is None or trip_score < trip_best:
            trip_best = trip_score
            witness = dict(rows_by_stage=(source, *stages), loads=travel)
        if stage_optimal:
            attained.add(trip_score)
            greedy_best = min(greedy_best, trip_score) if greedy_best else trip_score
            greedy_worst = max(greedy_worst, trip_score) if greedy_worst else trip_score
    return dict(initial=source, profiles=profiles, endpoint_relaxation=plan_score(
                solve_lanes(source, profiles[-1])), trips_scored=trips_scored,
                trip_optimum=trip_best, trip_witness=witness,
                all_stage_optimal_trip_scores=sorted(attained),
                stage_optimal_best=greedy_best, stage_optimal_worst=greedy_worst)


@lru_cache(maxsize=None)
def stage_score(profile, source):
    return plan_score(solve_lanes(source, profile))


def overlap():
    # Observer coordinates are only used to select windows. The solver gets lanes.
    world = ((-160, 0), (-80, 0), (0, 1), (80, 0), (100, 2))
    windows = []
    for observer_x in (-160, 80):
        view = [(x, lane) for x, lane in world if -100 <= x-observer_x <= 200]
        source = tuple(lane for _, lane in view)
        shared_index = next(i for i, item in enumerate(view) if item[0] == 0)
        options = optimal_targets_for(source, (1, 1, 1), shared_index)
        windows.append(dict(observer_x=observer_x, view=view,
                            optimum=plan_score(solve_lanes(source, (1, 1, 1))),
                            shared_car_destinations=options))
    assert windows[0]["shared_car_destinations"] == (2,)
    assert windows[1]["shared_car_destinations"] == (1,)
    return windows


def overlap_grid():
    # At the same five x coordinates as overlap(), vary every car's lane.
    # Two views contain the shared third row and two private rows apiece.
    denied = 0
    for lanes in product(range(3), repeat=5):
        left = set(optimal_targets_for(lanes[:3], (1, 1, 1), 2))
        right = set(optimal_targets_for(lanes[2:], (1, 1, 1), 0))
        denied += left.isdisjoint(right)
    return dict(lane_configurations=3**5, disjoint_shared_target_sets=denied)


def indistinguishable_worlds():
    positions = (-30, 0, 20, 210, 230, 250)
    worlds = []
    for lanes in ((0, 1, 2, 0, 0, 0), (0, 1, 2, 0, 1, 2)):
        observed = tuple((x, lane) for x, lane in zip(positions, lanes) if -100 <= x <= 200)
        worlds.append(dict(observed=observed, full_lanes=lanes,
                           global_optimum=plan_score(solve_lanes(lanes, (2, 2, 2))),
                           ego_destinations=optimal_targets_for(lanes, (2, 2, 2), 1)))
    assert worlds[0]["observed"] == worlds[1]["observed"]
    assert worlds[0]["ego_destinations"] == (2,) and worlds[1]["ego_destinations"] == (1,)
    return worlds


def main():
    output = Path(__file__).resolve().parent
    results = []
    for lanes, max_cars in ((2, 7), (3, 7), (4, 6), (5, 5)):
        results.extend(exhaustive_row(lanes, n) for n in range(max_cars+1))
    results.extend(exhaustive_row(3, n, with_history=True) for n in range(1, 5))
    with (output / "exhaustive.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=results[0])
        writer.writeheader()
        writer.writerows(results)
    spread, column = (0, 0, 1, 1, 2, 2), (2,) * 6
    two, three = (3, 3, 0), (2, 2, 2)
    scenarios = dict(overlap=overlap(), overlap_grid=overlap_grid(),
                     indistinguishable_worlds=indistinguishable_worlds(),
                     chain_formed=corridor(spread, (two, three)),
                     chain_column=corridor(column, (three, two, three)))
    for name, initial in (("free_midpoint_formed", spread), ("free_midpoint_column", column)):
        cases = []
        for left_count in range(7):
            profile = (left_count, 6-left_count, 0)
            case = corridor(initial, (profile, three))
            cases.append(dict(profile=profile, trip_optimum=case["trip_optimum"],
                              trips_scored=case["trips_scored"]))
        scenarios[name] = cases
    for name, source, profile in (
            ("column_forms", column, three), ("formed_stays", spread, three),
            ("column_drops_directly", column, two), ("formed_drops", spread, two),
            ("sorted_counterexample", (0, 0, 1), (0, 0, 1, 2)),
            ("balanced_target_counterexample", (0,)*7+(1,), (2, 2, 2, 2))):
        plan = solve_lanes(source, profile)
        scenarios[name] = dict(source=source, target_counts=profile, assigned=plan.target_lanes,
                               cut_flows=plan.cut_flows, score=plan_score(plan),
                               sorted_score=metrics(sorted(source), sorted(plan.target_lanes),
                                                    (0,) * len(source)))
    (output / "witnesses.json").write_text(json.dumps(scenarios, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({key: sum(row[key] for row in results) for key in
                      ("cases","assignments_scored","multiple_boundary_cases","ego_sets")}))
    print({name: (case["trip_optimum"], case["all_stage_optimal_trip_scores"])
           for name, case in scenarios.items() if name.startswith("chain")})


if __name__ == "__main__":
    main()
