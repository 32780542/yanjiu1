"""在同一条三变二再变三道路上，实时重跑指定的车群与策略。"""
import argparse
from pathlib import Path
import sys
from uuid import uuid4

import run as corridor


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cases = parser.add_mutually_exclusive_group()
    cases.add_argument("--case", choices=["222", "006", "321", "late006", "late222"],
                       help="六辆车的初始分布；late 表示靠近缩道才出现")
    cases.add_argument("--cars", type=int, choices=[6, 12, 18, 24], help="重跑配对实验的车数")
    parser.add_argument("--spacing", type=int, choices=[24, 40], default=24, help="车群初始层距，米")
    parser.add_argument("--random-lanes", action="store_true", help="使用随机占道实验的发车带")
    parser.add_argument("--mode", choices=["baseline", "matched", "matched_gap", "geometry",
                        "geometry_gap", "preview", "cropped", "visible"], default="baseline")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--gui", action="store_true")
    parser.add_argument("--delay", type=int, default=25, help="SUMO 窗口每 0.1 秒仿真步的毫秒延时")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    name = args.case or "222"
    seed = args.seed if args.seed is not None else 20
    if args.random_lanes and not args.cars:
        parser.error("--random-lanes 需要同时指定 --cars")
    if args.cars:
        sys.path.insert(0, str(corridor.HERE.parent))
        from holdout import initial
        from prospective import tape_for
        make_tape = tape_for if args.random_lanes else initial
        if args.seed is None:
            seed = 220101 if args.random_lanes else 120101
        name = "unbalanced" if args.random_lanes else "holdout"
        corridor.demand = lambda case, number: make_tape(args.cars, args.spacing, number)
    if args.mode in ("cropped", "visible"):
        sys.path[:0] = [str(corridor.HERE / "cropped"), str(corridor.HERE / "visible_slots")]
        if args.mode == "visible":
            from visible_policy import decide
        else:
            from crop_policy import decide
        corridor.matched = decide
    dest = args.out or corridor.ROOT / "tmp" / "corridor" / uuid4().hex[:10]
    corridor.run(args.mode, name, seed, dest, gui=args.gui, delay=args.delay)
    print(dest.resolve())


if __name__ == "__main__":
    main()
