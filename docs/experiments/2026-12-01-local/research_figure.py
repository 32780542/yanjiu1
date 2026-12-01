"""Plot a six-car assignment and a matched, single-event gap intervention."""
import csv
import gzip
import json
from pathlib import Path
from zipfile import ZipFile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import ListedColormap
import numpy as np

HERE = Path(__file__).parent


def configure():
    installed = {f.name for f in font_manager.fontManager.ttflist}
    cjk = next((name for name in ("Microsoft YaHei", "Noto Sans CJK SC", "SimHei",
                                  "PingFang SC", "Source Han Sans SC") if name in installed), None)
    if not cjk:
        raise RuntimeError("Install a Chinese sans-serif font before rendering")
    plt.rcParams.update({"font.family": cjk, "font.size": 10, "axes.unicode_minus": False,
                         "axes.spines.right": False, "axes.spines.top": False,
                         "axes.edgecolor": "#87939c", "axes.labelcolor": "#283946",
                         "text.color": "#233541", "xtick.color": "#455664",
                         "ytick.color": "#455664", "svg.fonttype": "path"})


def main():
    configure()
    with ZipFile(HERE/"study"/"burden_validation"/"records.zip") as z:
        arms = [json.loads(z.read(f"220101_6_24_{m}.json")) for m in ("baseline","geometry","preview")]
    assert len({r["metrics"]["first_frame"] for r in arms}) == 1
    shifts = np.array([[r["vectors"][stage] for stage in ("contract","expand")] for r in arms])
    totals = shifts.sum(axis=1)
    assert (totals.sum(axis=1) == 6).all()
    path = HERE/"gap"/"intervention_pairs"/"hard_stratum"/"evidence"/"cases"/"f1750_s120401"
    fig = plt.figure(figsize=(10.8,5.1), layout="constrained")
    columns = fig.add_gridspec(1,2, width_ratios=(1.12,1), wspace=.1)
    left = fig.add_subplot(columns[0])
    left.imshow(totals, cmap=ListedColormap(["#f1f4f4","#cde4de","#659e93","#285b58"]),
                vmin=-.5, vmax=3.5, aspect="auto")
    for row, arm in enumerate(arms):
        for col in range(6):
            a, b = shifts[row, :, col]
            left.text(col,row,f"{a} + {b}", ha="center",va="center",
                      color="white" if a+b>=2 else "#24433d",fontsize=11)
    left.set_xticks(range(6), arms[0]["ids"])
    left.set_yticks(range(3), ("11.24 原规则","逐阶段匹配","提前分工"))
    left.set_xlabel("车辆编号，格内为缩道次数 + 扩道次数")
    left.set_xticks(np.arange(-.5,6,1),minor=True)
    left.set_yticks(np.arange(-.5,3,1),minor=True)
    left.grid(which="minor",color="white",lw=2)
    left.tick_params(which="both",length=0)
    for spine in left.spines.values():
        spine.set_visible(False)
    left.set_title("(a)  六次跨线在车群中的分配",loc="left",pad=14,fontsize=13,weight="bold")

    right = columns[1].subgridspec(2,1,height_ratios=(1.8,1),hspace=.08)
    gap = fig.add_subplot(right[0])
    lateral = fig.add_subplot(right[1],sharex=gap)
    for mode, name, color, style in (("treatment","执行接收减速","#007f71","-"),
                                     ("cancel_300","取消本次减速","#bd622c","--")):
        with gzip.open(path/mode/"trace_300.csv.gz","rt") as f:
            rows = list(csv.DictReader(f))
        t = np.array([float(r["t"])-float(rows[0]["t"]) for r in rows])
        dx = [float(r["e_x"])-float(r["r_x"]) for r in rows]
        y0 = float(rows[0]["e_y"])
        y1 = float(rows[0]["r_y"])
        pct = [100*(float(r["e_y"])-y0)/(y1-y0) for r in rows]
        gap.plot(t,dx,color=color,label=name,ls=style,lw=2.2)
        lateral.plot(t,pct,color=color,ls=style,lw=2.2)
    gap.axhline(8,color="#65737b",lw=1,ls=":")
    gap.text(.02,8.13,"8 m 判据",fontsize=9,color="#54616b")
    gap.set_title("(b)  同一次并入中的后车调速",loc="left",pad=14,fontsize=13,weight="bold")
    gap.set(ylabel="两车纵向车头距（m）",ylim=(2,12),yticks=[2,4,6,8,10,12])
    gap.legend(loc="upper left",fontsize=9,frameon=False,ncol=2)
    plt.setp(gap.get_xticklabels(),visible=False)
    lateral.set(xlabel="触发后的时间（s）",ylabel="横移进度（%）",yticks=[0,50,100],
                xlim=(0,6),ylim=(-8,108))
    for ax in (gap,lateral):
        ax.grid(axis="y",color="#d9dfe1",lw=.6,zorder=0)
    for ext in ("png","svg"):
        fig.savefig(HERE/f"research_figure.{ext}",dpi=300,facecolor="white",bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    main()
