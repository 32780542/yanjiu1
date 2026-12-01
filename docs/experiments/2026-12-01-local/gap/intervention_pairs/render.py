"""Render the event-paired estimates from exact matched windows."""
import argparse
import csv
from pathlib import Path


def load(path):
    with path.open(encoding='utf8') as f:
        return list(csv.DictReader(f))


def render(folder,out):
    rows=load(folder/'pairs.csv')
    stats=load(folder/'counts.csv')
    total=stats[0]
    verified=[r for r in rows if r.get('verified')=='True']
    known=sum(int(total[k]) for k in ('both_strict','treated_only','cancel_only','neither_strict'))
    success=int(total['both_strict'])+int(total['treated_only'])
    canceled=int(total['both_strict'])+int(total['cancel_only'])
    net=int(total['treated_only'])-int(total['cancel_only'])
    key_names={'no_event':'窗内无启动','window_censored':'窗口截尾','unknown_unmatched':'触发前未匹配',
               'both_strict':'双方均完成','treated_only':'仅执行时完成','cancel_only':'仅取消时完成',
               'neither_strict':'双方均未达标','unknown_physical':'物理结果未知','reference_pending':'参考待跑','cancel_pending':'取消待跑'}
    report=['# 取消同一次接收调速，会不会改变指定邻车的并入结果？','']
    add=report.append
    add(f"在事先登记的 {len(rows)} 个观察窗中，有 {len(verified)} 个接收事件通过从 0 s 重放的逐帧同一性核验。对其中 {known} 个两支均可判定的事件，执行原接收速度上限时 {success} 个严格完成，单次取消时 {canceled} 个严格完成。逐个配对后，仅执行时完成 {total['treated_only']} 个，仅取消时完成 {total['cancel_only']} 个，完成数差为 {net:+d}。这里估计的是特定模型中执行一次速度上限的效果，条件是原控制器已经在预先选定的时间窗内提出该计划。[取样与干预定义](方法.md) · [所有预注册窗口](tables/pairs.csv)")
    add('\n| 触发首步 | 已确认同一个触发 | 双方均完成 | 仅执行时完成 | 仅取消时完成 | 双方均未达标 | 物理结果未知 |\n|---|---:|---:|---:|---:|---:|---:|')
    for s,name in zip(stats,['全部','首步接收上限压低目标速度','首步指令相同']):
        add('| '+' | '.join([name,*[s[k] for k in ('exact_pairs','both_strict','treated_only','cancel_only','neither_strict','unknown_physical')]])+' |')
    add(f"\n{total['no_event']} 个窗内没有启动，{total['window_censored']} 个窗因场次提前终止而不完整，{total['unknown_unmatched']} 个有启动但未能核对为同一初态；另有 {int(total['reference_pending'])+int(total['cancel_pending'])} 个窗缺少所需场次。物理结果未知的事件保留在已确认配对的分母。每个取消支只撤掉这个 R 本次计划的启动及保持限速，保留计划记忆。后续交通与其他车辆仍按原规则响应。[分类汇总](tables/counts.csv)")
    add('\n## 速度改变和严格并入是两件事\n')
    ever=sum(int(r['treated_binding_calls'])>0 for r in verified)
    held=sum(r['first_binding']=='False' and int(r['treated_binding_calls'])>0 for r in verified)
    add(f"在 {len(verified)} 个已匹配事件中，原接收上限至少在一个启动或保持帧约束了输出的有 {ever} 个，其中 {held} 个要到首帧以后才约束速度。从触发至 6 s，按纵横位置差超过 1 cm 或纵横速度差超过 1 cm/s 计，R 的物理轨迹出现差异 {total['r_difference_over_1cm_or_1cmps']} 对，E 出现差异 {total['e_difference_over_1cm_or_1cmps']} 对。严格终点同时要求目标正确、E 居中、R 始终是指定接收车和横移全窗 8 m 车头距，速度轨迹不同仍可能得到相同二值结果。[逐事件物理差](tables/pairs.csv)")
    common=[r for r in verified if r['category']=='both_strict']
    if common:
        dt=[float(r['treated_end'])-float(r['cancel_end']) for r in common]
        dx=[float(r['treated_min_gap'])-float(r['cancel_min_gap']) for r in common]
        add(f"\n在两支都严格完成的 {len(common)} 对中，执行原接收速度上限后 E 更早居中 {sum(x < -.01 for x in dt)} 次、同帧 {sum(abs(x) <= .01 for x in dt)} 次、更晚 {sum(x > .01 for x in dt)} 次。两支居中时刻之差（执行减取消）范围 {min(dt):.1f} 至 {max(dt):.1f} s；横移期最小 E−R 车头距之差范围 {min(dx):.2f} 至 {max(dx):.2f} m。")
    add('\n| 种子 | 每道流量 | 观察窗起点 | 启动时刻 | E–R 初距 | 首步压低速度 | 执行的物理结果 | 取消的物理结果 | 配对分类 |\n|---:|---:|---:|---:|---:|---|---|---|---|')
    outcomes={'strict':'严格完成','already_moving':'触发前已横移','centered_but_not_strict':'已居中，全窗未达标',
              'no_completion_by_6s':'6 s 内未完成','wrong_direction':'方向不同','aborted_to_source':'返回原道',
              'unknown_identity_or_track':'身份或轨迹缺失','unknown_early_stop':'提前结束'}
    for r in rows:
        dx=f"{float(r['initial_dx']):.2f} m" if r.get('initial_dx') else '—'
        lower={'True':'是','False':'否'}.get(r.get('first_binding'),'—')
        add('| '+' | '.join([r['seed'],r['flow'],r['window'],r.get('t') or '—',dx,lower,
            outcomes.get(r.get('treated_outcome'),'—'),outcomes.get(r.get('cancel_outcome'),'—'),key_names[r['category']]])+' |')
    if verified:
        e=verified[0]
        add(f"\n例如种子 {e['seed']}、每道 {e['flow']} 辆/时，{e['t']} s 的 E `{e['e']}`、R `{e['r']}`。分支发生前累计 {e['vehicle_frames']} 个车辆帧、{e['issued_commands']} 条发往 SUMO 的控制命令完全同摘要，当帧 {e['current_vehicle_count']} 辆的状态和驾驶器记忆也匹配。完整证据包含两支 0.1 s 的 E/R 轨迹及目标道最近第三车。[逐场短轨迹和输入指纹](evidence/cases)")
    add('\n该对照比起两条交通流中比较启动成功率，多控制了触发前的一切已观测物理状态、输入和驾驶器记忆。结论只覆盖两个独立种子、三个公开流量、固定取窗方式、原计划记忆及 6 s 终点。共享同一发车带的三个事件不能视为独立道路样本；这里按实际事件给出成败计数。[冻结协议](protocol.json) · [复核方法](方法.md)')
    out.write_text('\n'.join(report)+'\n',encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tables',type=Path);parser.add_argument('doc',type=Path)
    args=parser.parse_args();render(args.tables,args.doc)
