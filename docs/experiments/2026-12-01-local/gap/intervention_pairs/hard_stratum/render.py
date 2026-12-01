"""Render the final register, including missing windows and the rear-space trade-off."""
import argparse
import csv
from pathlib import Path
from statistics import median


def read(p):
    with p.open(encoding='utf8') as f:
        return list(csv.DictReader(f))


def num(value):
    return f'{float(value):.2f}' if value not in (None,'') else '—'


def render(tables,doc):
    rows=read(tables/'pairs.csv');summary=read(tables/'summary.csv');s=summary[-1]
    paired=[r for r in rows if r.get('verified')=='True']
    out=['# 确实缺隙且首帧确实减速时，取消这一次让速会怎样？','']
    add=out.append
    good=int(s['both_strict'])+int(s['treated_only']);ctrl=int(s['both_strict'])+int(s['cancel_only'])
    known=int(s['verified'])-int(s['unknown_physical'])
    add(f"预注册 {s['windows']} 个观察窗，实际完成参考仿真的 {s['reference_windows']} 个窗里入选 {s['selected']} 次，{s['verified']} 次从仿真起点重跑后精确配对。所选事件的 E 在触发时尚未显出横移、位于 R 前不足 8 m，接收限速也确实压低了本步速度指令。对物理结果可判的 {known} 对，执行本次上限时严格完成 {good} 次，取消时完成 {ctrl} 次；其中仅执行成功 {s['treated_only']} 次、仅取消成功 {s['cancel_only']} 次。这里报告的是这些预先选中的窄隙状态，分母与此前按时间取首个普通启动的 18 次独立。[方法与指标](方法.md) · [完整逐事件表](tables/pairs.csv)")
    add('\n| 每道流量 | 预设窗口 | 参考窗已跑 | 已选事件 | 无事件 | 精确配对 | 双成 | 仅执行成 | 仅取消成 | 均未成 | 物理未知 |\n|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|')
    for r in summary:
        add('| '+' | '.join(['合计' if r['flow']=='all' else r['flow'],*[r[k] for k in ('windows','reference_windows','selected','no_event','verified','both_strict','treated_only','cancel_only','neither_strict','unknown_physical')]])+' |')
    add(f"\n截至各窗首个合格启动或窗口结束，参考支共检查 {s['examined']} 个 `gap_start`，其中 E 仍居中且横向静止 {s['still']} 次，兼具 0–8 m 窄隙 {s['narrow_and_still']} 次，最后同时压低首步指令并入选 {s['selected']} 次。参考窗因碰撞等提前结束 {s['window_censored']} 个，未跑参考窗 {s['reference_pending']} 个，尚缺取消分支 {s['cancel_pending']} 个，触发前一致性无法确认 {s['unknown_unmatched']} 个。达到首例后不继续统计该窗的其他启动。[完整纳排表](tables/summary.csv)")
    add('\n## E 在哪个分支更早并入、间距怎样变化\n')
    for field,name,unit in [('center_delta_s','两支都实际居中时，居中时间差','s'),
                            ('actual_motion_min_gap_delta_m','两支都实际横移时，各自横移段最小 E−R 车头距差','m'),
                            ('whole_window_min_er_gap_delta_m','固定 6 s 共同观察窗的最小 E−R 车头距差','m')]:
        xs=[float(r[field]) for r in paired if r.get(field) not in (None,'')]
        if xs:
            add(f"{name}（执行减取消）在 {len(xs)} 对有定义，中位数 {median(xs):.2f} {unit}，范围 {min(xs):.2f} 至 {max(xs):.2f} {unit}。\n")
    add('全窗严格达标还要求 R 始终是目标道紧邻后车、整个横移期其他占道车也保持 8 m，最后 E 达到指定车道中心并横向停稳。部分事件只在一支真正起步或居中，因此不同时间/距离指标有不同分母。')
    add('\nE−R 使用有符号车头纵坐标差。固定 6 s 中两车即使仍分属不同车道也计算该差，E 后来落在 R 后方时取负值。这个固定时间窗的最小距差可以很大，不能当作两车始终同道时的安全净距改善。')
    add(f"\n配对后 6 s 内记录到 SUMO 碰撞的事件窗为执行 {s['treated_collisions_in_6s_windows']}、取消 {s['cancel_collisions_in_6s_windows']} 个，发生传送的事件窗分别为 {s['treated_teleports_in_6s_windows']}、{s['cancel_teleports_in_6s_windows']} 个。")
    add('\n## R 后方是否更紧\n')
    add('| 后车定义 | 有共同可观测时刻 | 最小距缩短 >1 cm | 差在 1 cm 内 | 最小距增加 >1 cm | 无法比较 | 最小距差的中位数；范围（m） |\n|---|---:|---:|---:|---:|---:|---|')
    for k,name in [('dynamic_rear','逐帧实际紧随后车'),('fixed_rear','触发帧已在 R 后方的指定 B')]:
        xs=[float(r[k+'_delta_m']) for r in paired if r.get(k+'_delta_m') not in (None,'')]
        values=f'{median(xs):.2f}；{min(xs):.2f} 至 {max(xs):.2f}' if xs else '—'
        add('| '+' | '.join([name,str(len(xs)),*[s[k+'_'+key] for key in ('tighter','same_within_1cm','wider','unavailable')],values])+' |')
    visible=sum(r.get('initial_b_visible')=='True' for r in paired)
    add(f"\n{len(paired)} 对中有 {visible} 对在触发时看得到原目标道后车 B。动态后车可因换道、超越和相邻车辆响应而更换；固定后车指标只追踪最初的同一辆 B。表中的差是两支在同一组可观察时刻分别取最小后再相减，个别车辆的两个最小值可能出现在不同帧。[逐对覆盖帧数、最小距和后车身份](tables/pairs.csv)")
    dyn=[r for r in paired if r.get('dynamic_rear_delta_m') not in (None,'')]
    if dyn:
        extreme=max(dyn,key=lambda r:float(r['dynamic_rear_delta_m']))
        add(f"\n动态后方差最大的种子 {extreme['seed']}、流量 {extreme['flow']}、{extreme['t']} s 事件中，执行支达到最小值时后车为 `{extreme['dynamic_rear_treated_min_id']}`，车头距 {num(extreme['dynamic_rear_treated_min'])} m；取消支则为 `{extreme['dynamic_rear_cancel_min_id']}`，距 {num(extreme['dynamic_rear_cancel_min'])} m。动态量按整条原目标车道上的实体事后计算，可以超过本车的感知距离。")
    for prefix,name in [('dynamic_rear','动态后车'),('fixed_rear','固定后车 B')]:
        spans=[int(r[prefix+'_common_ticks']) for r in paired if int(r[prefix+'_common_ticks'])>0]
        if spans:
            add(f"\n{name} 的 {len(spans)} 个可观测事件各覆盖 {min(spans)}–{max(spans)} 个共同采样帧，中位数 {median(spans):g} 帧；每帧间隔 0.1 s。")
    sole=next(z for z in read(tables/'rear_by_outcome.csv') if z['category']=='treated_only')
    if int(sole['pairs']):
        add(f"\n在仅执行接收限速时严格完成的 {sole['pairs']} 对中，动态后车最小距缩短 {sole['dynamic_rear_tighter']} 对，1 cm 内相同 {sole['dynamic_rear_same_within_1cm']} 对、增加 {sole['dynamic_rear_wider']} 对、无法比较 {sole['dynamic_rear_unavailable']} 对；固定原后车 B 的最小距缩短 {sole['fixed_rear_tighter']} 对，1 cm 内相同 {sole['fixed_rear_same_within_1cm']} 对、增加 {sole['fixed_rear_wider']} 对、无法比较 {sole['fixed_rear_unavailable']} 对。[成败与后方紧缩交叉表](tables/rear_by_outcome.csv)")
    shown=[]
    for category in ('treated_only','cancel_only'):
        first=next((r for r in paired if r['category']==category),None)
        if first:
            shown.append(first)
    tighter=next((r for r in paired if r['dynamic_rear_change']=='tighter'),None)
    if tighter and tighter not in shown:
        shown.append(tighter)
    if not shown:
        shown=paired[:2]
    if shown:
        add('\n## 可按车号复算的事件\n')
        add('下表按预注册顺序取两个翻转方向各自最早的一例，以及动态后方最小距缩短的首例；相同事件只列一次。三类均缺时列前两对。')
        add('\n| 种子 / 每道流量 | 触发 t（s） | E / R | 初距（m） | 执行 / 取消的物理分类 | 横移最小距，执行 / 取消（m） | 动态后车最小距，执行 / 取消（m） |\n|---|---:|---|---:|---|---|---|')
        zh={'strict':'严格完成','already_moving':'起初已横移','no_completion_by_6s':'6 s 未完成','centered_but_not_strict':'居中但全窗未达标','aborted_to_source':'回到源道','wrong_direction':'方向不同'}
        for r in shown:
            add(f"| {r['seed']} / {r['flow']} | {r['t']} | `{r['e']}` / `{r['r']}` | {num(r['initial_dx'])} | {zh.get(r['treated_outcome'],r['treated_outcome'])} / {zh.get(r['cancel_outcome'],r['cancel_outcome'])} | {num(r.get('treated_actual_motion_min_gap_m'))} / {num(r.get('cancel_actual_motion_min_gap_m'))} | {num(r.get('dynamic_rear_treated_min'))} / {num(r.get('dynamic_rear_cancel_min'))} |")
    add('\n每个相同状态、相同先前输入的分支只取消 R 这次速度上限，保留计划记忆并让其他车辆继续按原规则反馈。成败和间距差可归因于这一具体模型干预；不同窗共享发车带，样本按窄隙且实际改速筛选，无法据此推断自然驾驶员发生率或全部接收启动的平均效果。[原 18 对](../README.md) · [取样协议](protocol.json) · [完整短轨迹](evidence/cases)')
    doc.write_text('\n'.join(out)+'\n',encoding='utf8')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('tables',type=Path);p.add_argument('doc',type=Path)
    a=p.parse_args();render(a.tables,a.doc)
