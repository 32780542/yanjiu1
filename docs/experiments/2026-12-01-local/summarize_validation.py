"""Summarize completed, first-frame-paired physical reconstructions."""
import argparse
import csv
from itertools import product
from pathlib import Path

SIZES = (6, 12, 18, 24)
MODES = ("baseline", "geometry", "preview", "cropped", "visible")
LABEL = dict(zip(MODES, ("11.24", "逐阶段匹配", "提前分工", "视野截段匹配", "端点可见性匹配")))
STAGES = ("form", "contract", "expand")


def read(file):
    with file.open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def all_stages(row):
    return all(row[key] == "True" for key in STAGES)


def summarize(file, cropped, visible):
    cases = {}
    for r in read(file) + read(cropped) + read(visible):
        key = tuple(int(r[k]) for k in ("size", "spacing", "seed"))
        case = cases.setdefault(key, {})
        assert r["mode"] not in case
        case[r["mode"]] = r
    pairs = {key: case for key, case in cases.items() if set(case) == set(MODES)}
    for case in pairs.values():
        assert len({r["first_frame"] for r in case.values()}) == 1
        assert len({r["input_sha"] for r in case.values()}) == 1
    totals = sum(len(group) for group in pairs.values())
    failed = sum(int(r["arrived"]) != int(r["size"]) for group in pairs.values() for r in group.values())
    late = sum(int(r["initial"]) != int(r["size"]) for group in pairs.values() for r in group.values())
    collisions, teleports = [sum(int(r[k]) for g in pairs.values() for r in g.values())
                             for k in ("collided", "teleported")]
    unequal = sum(len(set(g["baseline"]["initial_lanes"].split("/"))) > 1 for g in pairs.values())
    lines = ["# 初始车道人数随机的配对检验", "",
             f"五种方法共有 {len(pairs)} 个完整配对初态，逐案核对了发车输入与真实首帧。其中 {unequal} 个初态的三个车道人数不全相同。共 {totals} 次仿真，首帧尚未全体入路 {late} 次，到结束仍未全体驶出 {failed} 次，碰撞记录 {collisions} 个、瞬移记录 {teleports} 个。",
             "", "每一列表示在预定道路位置，原班车辆已经连续一秒满足人数均衡、实际横向居中、纵向距离和速度要求的案例数。最后一列要求同一个初态在三个位置都达标。", "",
             "| 车数 | 方法 | 初态数 | 上游形成 | 缩为两道 | 恢复三道 | 同一次三段都成功 |",
             "|---:|---|---:|---:|---:|---:|---:|"]
    for size, mode in product(SIZES, MODES):
        rows = [g[mode] for (n, _, _), g in pairs.items() if n == size]
        passed = [sum(r[stage] == "True" for r in rows) for stage in STAGES]
        lines.append(f"| {size} | {LABEL[mode]} | {len(rows)} | " + " | ".join(map(str, passed))
                     + f" | {sum(map(all_stages, rows))} |")
    lines += ["", "## 排齐队形时是否也达到了最少换道", "",
              "各规模都能在三道和两道均分。上游、中段、末段均排齐时，从上游到中段和从中段到末段各自的最少跨线数都是车数的一半。下表保留全部配对初态为分母。单车重复出动的情况由逐车轨迹另行检验。", "",
              "| 车数 | 方法 | 初态数 | 三段都排齐 | 排齐且缩道达到下界 | 排齐且扩道达到下界 | 排齐且两段都达下界 |",
              "|---:|---|---:|---:|---:|---:|---:|"]
    for size, mode in product(SIZES, MODES):
        rows = [g[mode] for (n, _, _), g in pairs.items() if n == size]
        formed = [r for r in rows if all_stages(r)]
        at_min = [(int(r["contract_moves"]) == size // 2, int(r["expand_moves"]) == size // 2)
                  for r in formed]
        assert all(int(r[k]) >= size // 2 for r in formed for k in ("contract_moves", "expand_moves"))
        n1 = sum(c for c, e in at_min)
        n2 = sum(e for c, e in at_min)
        both = sum(c and e for c, e in at_min)
        lines.append(f"| {size} | {LABEL[mode]} | {len(rows)} | {len(formed)} | {n1} | {n2} | {both} |")
    lines.extend(["", "## 哪些初态发生了变化", "",
        "以下只比较同一初态三段都成功的结局。两种方法都失去队形时，同样计入总数。",
        "", "| 车数 | 对照方法 | 两种均成 | 仅对照成功 | 仅端点可见性成功 | 两种均未三段完成 |",
        "|---:|---|---:|---:|---:|---:|"])
    for size, method in product(SIZES, MODES[:-1]):
        outcomes = [(all_stages(g[method]), all_stages(g["visible"]))
                    for (n, _, _), g in pairs.items() if n == size]
        counts = [outcomes.count(p) for p in ((True, True), (True, False), (False, True), (False, False))]
        lines.append(f"| {size} | {LABEL[method]} | " + " | ".join(map(str, counts)) + " |")
    lines.extend(["", "种子、发车带生成法、五种策略的冻结时间见[试验设计](protocol.md)。"
                  "各阶段实测跨线及原版三个方法的下界见[逐案记录](prospective_cases.csv)，"
                  "新的两种方法分别见[视野截段记录](cropped_cases.csv)和[端点可见性记录](visible_cases.csv)。", ""])
    lines.extend(["使用[生成器](prospective.py)及[两种截段控制器的重跑入口](cropped_validation.py)"
                  "可以重新生成数据。[冻结指纹](prospective_fingerprints.json)记录了执行版本。"
                  "首个种子的完整轨迹可以从世界横向坐标独立复算跨线，归档内的 audit.json 给出各例核验数。"
                  "[轨迹归档](prospective_evidence.zip) · [归档与复核脚本](archive_samples.py)", ""])
    return "\n".join(lines)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference", type=Path)
    p.add_argument("cropped", type=Path)
    p.add_argument("visible", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    args.output.write_text(summarize(args.reference, args.cropped, args.visible), encoding="utf8")
