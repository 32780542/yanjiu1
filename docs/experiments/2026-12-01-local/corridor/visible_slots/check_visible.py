"""Exact-window inclusion, end-slot rejection and the one-line control ablation."""
import inspect
import json
from run_visible import corridor
import check_geometry as old_checks
import crop_policy
from crop_policy import by_lane,physical_fit,r,templates
from visible_policy import boundary_explanations,decide


def check():
    assert inspect.getsource(crop_policy.decide)==inspect.getsource(decide).replace(
        '    choices=visible_choices(choices,group,ego,lanes,d)\n','')
    old_checks.decide=decide
    controller=old_checks.run()
    # The inherited generic subwindow test checks the larger crop template
    # family. Test admissibility below with the actual longitudinal sensor.
    exact=0
    maximum=0.
    for n in (5,7,11,24,36):
        for lanes in (2,3):
            for mirror in (False,True):
                cars=old_checks.ideal(n,lanes,r.CRUISE,mirror)
                d=r.desired_spacing(r.CRUISE)
                points=sorted({c.x for c in cars})
                middle=[(a+b)/2 for a,b in zip(points,points[1:])]
                limits=[points[0]-d,*middle,points[-1]+d]
                for i,lo in enumerate(limits[:-1]):
                    for hi in limits[i+1:]:
                        window=[c for c in cars if lo<=c.x<=hi]
                        choices=templates(len(window),lanes,True)
                        mean=sum(c.x for c in window)/len(window)
                        legal=tuple(t for t in choices if all(boundary_explanations(t,lanes,mean,d,lo,hi,0.)))
                        fit=physical_fit(window,by_lane(window,lanes),legal,d)
                        assert fit is not None and fit[0]<1e-15
                        maximum=max(maximum,fit[0])
                        exact+=1
    head=((0,0),(1,1),(0,2),(2,2))
    assert not boundary_explanations(head,3,100.,30.,0.,140.)[0]
    assert boundary_explanations(head,3,100.,30.,0.,118.)[0]==('hidden_ahead',)
    tail=((0,0),(2,0),(1,1),(0,2))
    assert boundary_explanations(tail,3,100.,30.,70.,180.)[1]==('possible_true_single_outer_tail',)
    assert 'hidden_behind' in boundary_explanations(tail,3,100.,30.,80.,180.)[1]
    return dict(ego_checks=controller['controller_checks'],max_ego_position_error=controller['max_position_error_m'],
        max_cruise_error=controller['max_cruise_speed_error_mps'],physical_x_windows_at_zero_tolerance=exact,
        max_window_squared_error=maximum,head_rejection=True,tail_censor_vs_legal_termination=True,
        sole_change_to_decide='one template filter')


if __name__=='__main__':
    print(json.dumps(check(),indent=2))
