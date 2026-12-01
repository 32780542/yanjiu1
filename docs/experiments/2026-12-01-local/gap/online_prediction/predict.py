"""Read-only logging at the actual call from the frozen receiver to its gap solver."""
from collections import Counter
import sys


def hooks(runtime,policy,solver):
    adapter={}
    first=set();eligible=set()
    records=[];starts=[];calls=Counter()
    original=solver.plan_gap
    class Tracks(runtime.n.LocalTracks):
        def observe(self,ego_id,*args):
            seen=super().observe(ego_id,*args)
            adapter['r']=ego_id
            adapter['tracks']=self.tracks[ego_id]
            return seen

    def watch(receiver_speed,entrant,leader=None,follower=None,**bounds):
        caller=sys._getframe(1)
        assert caller.f_code is policy.receiving_speed.__code__ and not bounds
        local=caller.f_locals
        ego,e,f,b=[local[k] for k in ('ego','entrant','lead','rear')]
        assert local['target'][e.track]==local['target'][ego.track]==ego.lane
        assert abs(e.lane-ego.lane)==1 and 0<=e.x-ego.x<=25
        ids={track:key for key,track in adapter['tracks'].items()}
        r_id,e_id=adapter['r'],ids[e.track]
        key=(e_id,r_id)
        assert r_id!=e_id
        result=original(receiver_speed,entrant,leader,follower,**bounds)
        predicted='infeasible' if not result.feasible else 'active' if result.brake>=.01 else 'coast'
        calls['calls']+=1;calls[predicted]+=1;calls['reason_'+result.reason]+=1
        issue='already_moving' if abs(e.y-(e.lane+.5)*3.3)>.05 or abs(e.vy)>=.05 else 'not_ahead' if entrant.dx<=0 else ''
        first_call=key not in first
        first_good=not issue and key not in eligible
        first.add(key)
        if first_good: eligible.add(key)
        if predicted=='active':
            starts.append((ego.time,e_id,r_id,result.brake,entrant.dx))
        if first_call or first_good:
            assert receiver_speed==ego.speed and entrant.dx==e.x-ego.x and entrant.speed==e.speed
            row=dict(t=ego.time,e=e_id,r=r_id,f=ids[f.track] if f else '',b=ids[b.track] if b else '',
                     source=e.lane,target=ego.lane,initial_dx=entrant.dx,ego_v=receiver_speed,entrant_v=entrant.speed,
                     initial_x=ego.x,receiver_y=ego.y,receiver_vy=ego.vy,entrant_y=e.y,entrant_vy=e.vy,
                     leader_dx=leader.dx if leader else None,leader_v=leader.speed if leader else None,
                     follower_dx=follower.dx if follower else None,follower_v=follower.speed if follower else None,
                     selected_local_group=len(local['group']),receiver_target=local['target'][ego.track],
                     entrant_target=local['target'][e.track],first_call=int(first_call),first_eligible=int(first_good),
                     inapplicable=issue,solver_class=predicted,prediction='not_applicable' if issue else predicted,
                     solver_feasible=int(result.feasible),brake=result.brake,reason=result.reason)
            records.append(row)
        return result
    return Tracks,watch,records,starts,calls
