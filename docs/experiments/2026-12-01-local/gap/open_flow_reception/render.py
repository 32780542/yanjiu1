"""Render the compact Chinese experiment report directly from the verified paired rows."""
import argparse
from pathlib import Path
from flow_summary import table


def render(tables, document):
    cases = table(tables/'same_tape_pairs.csv')
    flows = table(tables/'flow_trigger_summary.csv')
    cuts = table(tables/'initial_gap_summary.csv')
    traff = table(tables/'flow_traffic_summary.csv')
    common = table(tables/'same_six.csv')
    entries = table(tables/'paired_entry.csv')
    burdens = table(tables/'burden_pairs.csv')
    pooled = next(r for r in flows if r['flow']=='pooled')
    group = {r['initial_reference_gap']:r for r in cuts if r['flow']=='pooled'}
    metric = {(r['flow'],r['metric']):r for r in traff}

    def count(rows, field):
        return sum(int(r[field]) for r in rows)

    def ratio(n, d):
        return f'{n}/{d}（{100*int(n)/int(d):.1f}%）' if int(d) else f'{n}/{d}'

    def both(rows, field):
        return f"{count(rows,'geometry_'+field)} → {count(rows,'gap_'+field)}"

    def interval(col):
        return '—' if not col else f'{float(col):.2f}'

    out = ['# 连续来车时，接收车选中的邻车实际并入了吗？','']
    write = out.append
    starts, good, unknown = (int(pooled[k]) for k in ('starts','strict','unknown_or_preexisting'))
    low = group['under_8m']
    write(f"在 {len(cases)} 条 600 s 发车带上，开启既有接收调速的局部几何控制器共启动 {starts} 次。按启动时点名的 E、R 查真实轨迹，{ratio(good,starts)} 在 6 s 内完成了指定并入，且整个横移窗满足 8 m 车头距。起初不足 8 m 的启动中，严格完成 {ratio(low['strict'],low['starts'])}。同一发车带关闭、开启接收调速时，上游自然六车组总数为 {both(cases,'nat_formed')}，原六辆在缩、扩两处都保持稳定的数量为 {both(cases,'nat_both')}。[运行与判定方法](方法.md) · [逐带数据](tables/same_tape_pairs.csv)")
    write('\n## 从触发到实际并入\n')
    write('下表以一次实际 `gap_start` 为一项；一个有向车对可以再次启动。横移、居中和严格完成逐级检查。对启动前已在运动的车辆保留未知，无法回溯其整次横移是否达标。')
    write('\n| 每道流量 | 种子数 | 启动 | 已在横移 / 其他未知 | 开始朝目标横移 | 在目标道居中 | 居中时在 R 前 | 全窗严格通过 | 首帧确实压低指令 / 其中严格 |')
    write('|---|---:|---:|---:|---:|---:|---:|---:|---:|')
    for r in flows:
        write(f"| {'合计' if r['flow']=='pooled' else r['flow']} | {r['paired_tapes']} | {r['starts']} | {r['source_already_moving']} / {r['unknown']} | {r['new_motion']} | {r['target_centered']} | {r['ahead_center']} | {r['strict']} | {r['first_command_lower']} / {r['on_first_lowered_strict']} |")
    write(f"\n其中，{pooled['source_already_moving']} 次在启动前已横移，{pooled['unknown']} 次因实体或后续轨迹不全而未知；在剩余 {starts-unknown} 次启动中，严格完成 {ratio(good,starts-unknown)}。已居中但全窗未达标 {pooled['centered_not_strict']} 次，6 s 内未完成 {pooled['ended_no_completion']} 次，朝反向移动 {pooled['wrong_direction']} 次，横移后退回源道 {pooled['aborted']} 次。按触发后 3 s 内起步、4.2 s 内居中的时间条件，严格完成 {pooled['strict_start_by3_end_by4_2']} 次。全部严格事件的触发至居中时长中位数为 {interval(pooled['median_strict_completion_s'])} s，横移期间最小 E–R 车头距的中位数为 {interval(pooled['median_strict_min_rear_m'])} m。[完整逐次记录](tables/all_receptions.csv.gz)")
    write(f"\n{pooled['first_command_lower']} 次启动的首帧，接收限速确实压低了与普通安全限速合成后的指令，其中 {ratio(pooled['on_first_lowered_strict'],pooled['first_command_lower'])} 严格完成。初距不足 8 m 且首帧指令确实降低的启动中为 {ratio(low['strict_if_first_lower'],low['first_lower'])}。其余启动的首帧可能已由队形调速或安全速度限制，保持期内还可能起作用。车流持续变化，按触发状态划分的这些比例只表示随后观察到的动作。[按初距和首帧指令分层](tables/initial_gap_summary.csv)")
    write('\n种子 120201 展示两个均从窄隙启动且首帧限速确实生效的例子。每道 1500 档，542.6 s 时 E `v1_04943` 位于 R `v0_04957` 前 1.25 m，2.2 s 后开始横移，再过 1.0 s 在指定道居中，横移窗内最小 E–R 间距 9.13 m。每道 1750 档，440.7 s 时 E `v1_03943` 位于 R `v1_03926` 前 1.30 m，1.8 s 后开始横移，再过 1.0 s 在 R 前居中；横移帧内最小 E–R 间距仅 0.55 m，R 也未始终占用指定车道。后例按严格定义未达标，间距取整个横移窗，包含两车仍有横向分离的时刻。[逐事件实测](tables/all_receptions.csv.gz)')
    write('\n## 同一车流上的交错形成和保持\n')
    write('各格按“关闭接收调速 → 开启接收调速”排列。自然六车只在上游实际稳定后锁定同一批成员，之后两处的队形分别检查。固定请求组按共同发车顺序每六辆分组。')
    write('\n| 每道流量 | 固定请求组总数，各支 | 固定组上游成形 | 固定组两处都保持 | 自然组上游成形 | 自然原班缩道后保持 | 自然原班扩道后保持 | 自然原班两处都保持 |')
    write('|---|---:|---:|---:|---:|---:|---:|---:|')
    for r in flows:
        sub = [c for c in cases if r['flow']=='pooled' or c['flow']==r['flow']]
        vals = [both(sub, name) for name in ('req_formed','req_both','nat_formed','nat_neck','nat_out','nat_both')]
        write('| '+' | '.join([r['flow'] if r['flow']!='pooled' else '合计',str(count(sub,'geometry_req_total')),*vals])+' |')
    natural = [r for r in common if r['kind']=='natural_upstream']
    write(f"\n两支分别在 {ratio(count(cases,'geometry_nat_both'),count(cases,'geometry_nat_formed'))}、{ratio(count(cases,'gap_nat_both'),count(cases,'gap_nat_formed'))} 的上游自然组中保住原六辆。逐带找到两支都曾在上游形成且成员完全相同的 {count(natural,'same_six_formed_both')} 组。双方都保住 {count(natural,'retained_by_both')} 组，只有原几何支保住 {count(natural,'retained_only_base')} 组，只有造隙支保住 {count(natural,'retained_only_candidate')} 组，双方都没保住 {count(natural,'retained_by_neither')} 组。自然组可以有重叠成员。[逐带共有成员比较](tables/same_six.csv)")
    local = [(stage,both(cases,stage+'_good_windows'),both(cases,stage+'_eligible_windows')) for stage in ('up','neck','out')]
    write('\n若在三个截面各自重新寻找当时连续的六辆，合格窗口和具有完整观察窗的分母如下。')
    write('\n| 截面 | 两支合格窗口 | 两支可观测窗口 |\n|---|---:|---:|')
    for (stage, good_n, eligible), name in zip(local,['上游','缩道后','扩道后']):
        write(f'| {name} | {good_n} | {eligible} |')
    write('\n## 越线、安全和未完成\n')
    write(f"两支分别申请 {both(cases,'requested')} 辆，实际入场 {both(cases,'entered')} 辆，驶出 {both(cases,'arrived')} 辆。未入场 {both(cases,'not_entered')}，停场仍在路上 {both(cases,'left_in_road')}。SUMO 记录碰撞 {both(cases,'collision')}、传送 {both(cases,'teleports')}。在两支均入场的 {count(entries,'both_entered')} 辆中，实际入场时刻、车道、前端坐标、速度发生差异的分别为 {count(entries,'time_diff')}、{count(entries,'lane_diff')}、{count(entries,'x_diff')}、{count(entries,'speed_diff')} 辆。[逐带实测入场](tables/paired_entry.csv)")
    write('\n| 指标 | 关闭 → 开启 | 按发车带增加 / 持平 / 减少 |\n|---|---:|---:|')
    names = [('nat_both','自然原班两处都保持'),('all_crossings','全路物理越线'),('neck_repeat_vehicles','缩道段重复越线车辆'),('out_repeat_vehicles','扩道段重复越线车辆'),('neck_reversal_events','缩道段往返次数'),('out_reversal_events','扩道段往返次数')]
    for key, name in names:
        m = metric['pooled',key]
        write(f"| {name} | {m['geometry_total']} → {m['gap_total']} | {m['increase']} / {m['tie']} / {m['decrease']} |")
    write('\n| 同一辆车的区间越线 | 次数减少 | 相等 | 增加 |\n|---|---:|---:|---:|')
    for stage, name in [('neck','缩道段'),('out','扩道段')]:
        entries_s = [r for r in burdens if r['stage']==stage]
        write(f"| {name} | {count(entries_s,'fewer_cross')} | {count(entries_s,'equal_cross')} | {count(entries_s,'more_cross')} |")
    write('\n两策略共享发车输入，每次发车带是一次配对单位。开启调速后，其他车辆可以改变速度、横移和队友；开启组的某次成功并入不能解释为关闭组会错过的同一次并入。SUMO 的成败也只限于本路网、需求、控制器和本次观察窗。[逐种子逐流量的政策差](tables/traffic_differences.csv) · [逐流量配对增减](tables/flow_traffic_summary.csv) · [测量与复算](方法.md)')
    document.write_text('\n'.join(out)+'\n', encoding='utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tables',type=Path)
    parser.add_argument('document',type=Path)
    args = parser.parse_args()
    render(args.tables,args.document)
