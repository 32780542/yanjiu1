"""Inner witnesses and outer Farkas certificates for a locally observed receiver."""
from dataclasses import dataclass
from fractions import Fraction as Q

import numpy as np
from scipy.optimize import linprog


def rational(x):
    # Decimal input to nanometre / nanometre-per-second precision.
    return Q(str(round(float(x), 9)))


@dataclass(frozen=True)
class Situation:
    speed: float
    entrant: tuple
    leader: tuple | None = None
    follower: tuple | None = None


def constraints(s, uncertainty):
    """Each row requires c+d*t+e*t²+sign*z(t) >= 0 after its start."""
    v = rational(s.speed)
    e, ve = map(rational, s.entrant)
    h = rational(uncertainty)
    rows = [("entrant_rear",3,e-8,ve-v,-h/2,1)]
    if s.leader is not None:
        f, vf = map(rational,s.leader)
        rows += [("receiver_front",0,f-Q("5.5"),vf-v,-h/2,1),
                 ("entrant_front",3,f-e-8,vf-ve,-h,0)]
    if s.follower is not None:
        b, vb = map(rational,s.follower)
        rows.append(("receiver_rear",0,-b-Q("5.5"),v-vb,-h/2,-1))
    return rows


def floor_at(c,d,e,h):
    ts = [Q(0),h]
    if e > 0 and 0 < -d/(2*e) < h:
        ts.append(-d/(2*e))
    return min((c+d*t+e*t*t,t) for t in ts)


def exact_minimum(brakes, step, rows):
    """Reconstruct exactly; evaluate both endpoints and every interior minimum."""
    z = u = Q(0)
    worst = None
    for i,b in enumerate(brakes):
        t = i*step
        for name, start,c,d,e,sign in rows:
            if t < start:
                continue
            m, dt = floor_at(c+d*t+e*t*t+sign*z, d+2*e*t+sign*u, e+sign*b/2, step)
            candidate = (m, t+dt, name)
            if worst is None or candidate < worst:
                worst = candidate
        z += u*step + b*step**2/2
        u += b*step
    return worst


def witness(s,uncertainty,step):
    n = int(4/step)
    rows = constraints(s,uncertainty)
    cap = min(Q("4.5"), rational(s.speed))
    samples = {i*step for i in range(n+1)}
    for _ in range(16):
        a, rhs = [], []
        for t in sorted(samples):
            # z(t) = sum b_j times area of the integrated braking impulse.
            coefs = [(max(Q(0),t-j*step)**2-max(Q(0),t-(j+1)*step)**2)/2 for j in range(n)]
            for _,start,c,d,e,sign in rows:
                if t >= start:
                    a.append([-sign*z for z in coefs])
                    rhs.append(c+d*t+e*t*t)
        a.append([step]*n)
        rhs.append(cap)
        r = linprog(np.ones(n), A_ub=np.asarray(a,float),b_ub=np.asarray(rhs,float),
                    bounds=(0,2), method="highs")
        if not r.success:
            return None
        brakes=[Q(float(b)).limit_denominator(10**7) for b in r.x]
        if min(brakes)<0 or max(brakes)>2 or sum(brakes)*step>cap:
            return None
        margin,t,name = exact_minimum(brakes,step,rows)
        if margin>=0:
            return dict(step=step, brakes=brakes, min_margin=margin, at=t, constraint=name)
        if t in samples:
            return None
        samples.add(t)
    return None


def outside(s,uncertainty,step):
    # Relax to node loss of speed u >= 0 and loss of distance z >= 0.
    # Coefficients are rational, the LP only proposes a separating combination.
    n = int(4/step)
    k = n+1
    dim = 2*k
    cap = min(Q("4.5"), rational(s.speed))
    upper = [cap]*k + [4*cap]*k
    rows, rhs, labels = [], [], []

    def add(terms, bound, label):
        row = [Q(0)]*dim
        for col,coef in terms.items():
            row[col] = Q(coef)
        rows.append(row)
        rhs.append(Q(bound))
        labels.append(label)

    add({0:1},0,"initial_speed")
    add({k:1},0,"initial_distance")
    gaps = constraints(s, uncertainty)
    for i in range(k):
        t = i*step
        # Integral of min(2*t,cap) is an exact upper bound for any brake.
        ramp = min(t,cap/2)
        add({k+i:1},ramp*ramp+cap*(t-ramp),"absolute_distance_cap")
        for label,start,c,d,e,sign in gaps:
            if t>=start:
                add({k+i:-sign},c+d*t+e*t*t,label)
        if i<n:
            add({i:1,i+1:-1},0,"monotone_speed_loss")
            add({i:-1,i+1:1},2*step,"brake_limit")
            add({k+i:1,k+i+1:-1,i:step},0,"lower_integral")
            add({k+i:-1,k+i+1:1,i+1:-step},0,"upper_integral")
    # Minimize the uniform violation, retaining compact variable bounds.
    matrix = np.column_stack((np.asarray(rows,float), -np.ones(len(rows))))
    answer = linprog([0]*dim+[1],A_ub=matrix,b_ub=np.array(rhs,float),
                     bounds=[(0,float(v)) for v in upper]+[(0,None)],method="highs")
    if not answer.success or answer.fun <= 1e-9:
        return None
    weights = [max(Q(0), Q(float(-d)).limit_denominator(10**7)) for d in answer.ineqlin.marginals]
    # For feasible X, min_box (A^T lambda)*X <= lambda*b. Re-evaluate
    # the entire inequality with exact rationals, even with rounded duals.
    nonzero = [(i,g) for i,g in enumerate(weights) if g>0]
    lhs = [sum(g*rows[i][j] for i,g in nonzero) for j in range(dim)]
    lower_bound = sum(min(Q(0),v)*ub for v,ub in zip(lhs,upper))
    right = sum(g*rhs[i] for i,g in nonzero)
    if lower_bound>right:
        return dict(step=step, proof_gap=lower_bound-right,
                    weights=[(i,labels[i],str(g)) for i,g in nonzero])
    return None


def certify(s,uncertainty=0.,meshes=(.5,.25)):
    for mesh in meshes:
        h = rational(mesh)
        if h<=0 or (Q(3)/h).denominator!=1 or (Q(1)/h).denominator!=1:
            raise ValueError("Use a positive mesh dividing both preparation and lateral intervals")
        p = witness(s,uncertainty,h)
        if p is not None:
            return "witness",p
        q = outside(s,uncertainty,h)
        if q is not None:
            return "impossible",q
    return "unresolved",{}
