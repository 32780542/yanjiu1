"""Replay archived certificates with rational arithmetic, without optimizing."""
import csv
import json
from fractions import Fraction as F

from compare import HERE, inputs


def gaps(s,t,z,alpha):
    # Reverse-map from the receiver's displacement deficit to actual positions.
    xr=s.speed*t-z
    xe=s.entrant[0]+s.entrant[1]*t
    uncertainty=alpha*t*t/2
    if t>=3:
        yield "entrant_rear",xe-uncertainty-xr-8
    if s.leader:
        xf=s.leader[0]+s.leader[1]*t
        yield "receiver_front",xf-uncertainty-xr-F("5.5")
        if t>=3:
            yield "entrant_front",xf-uncertainty-(xe+uncertainty)-8
    if s.follower:
        xb=s.follower[0]+s.follower[1]*t
        yield "receiver_rear",xr-(xb+uncertainty)-F("5.5")


def audit_witness(s,alpha,h,p):
    bs=list(map(F,p["brakes"]))
    assert len(bs)*h==4 and min(bs)>=0 and max(bs)<=2
    assert h*sum(bs)<=min(s.speed,F("4.5"))
    deficit=loss=F(0)
    least=None
    for j,b in enumerate(bs):
        vals=[]
        for frac in [F(0),F(1,2),F(1)]:
            dt=h*frac
            vals.append(dict(gaps(s,j*h+dt,deficit+loss*dt+b*dt*dt/2,alpha)))
        for name,y0 in vals[0].items():
            ym,y1=vals[1][name],vals[2][name]
            # Recover the quadratic on [0,1] from independent physical samples.
            c2=2*(y0+y1-2*ym)
            c1=y1-y0-c2
            minimum=min(y0,y1)
            if c2>0 and 0 < -c1/(2*c2) < 1:
                minimum=min(minimum,y0-c1*c1/(4*c2))
            least=minimum if least is None else min(least,minimum)
        deficit+=loss*h+b*h*h/2
        loss+=b*h
    assert least==F(p["min_margin"]) and least>=0


def outer_slacks(s,alpha,h,vector):
    n=int(4/h)+1
    u,x=vector[:n],vector[n:]
    yield "initial_speed",-u[0]
    yield "initial_distance",-x[0]
    cap=min(s.speed,F("4.5"))
    for i in range(n):
        t=i*h
        bound=t*t if 2*t<=cap else cap*t-cap*cap/4
        yield "absolute_distance_cap",bound-x[i]
        yield from gaps(s,t,x[i],alpha)
        if i+1<n:
            du=u[i+1]-u[i]
            dz=x[i+1]-x[i]
            yield "monotone_speed_loss",du
            yield "brake_limit",2*h-du
            yield "lower_integral",dz-h*u[i]
            yield "upper_integral",h*u[i+1]-dz


def audit_impossible(s,alpha,h,p):
    terms=[(i,name,F(w)) for i,name,w in p["weights"]]
    assert all(w>=0 for _,_,w in terms)
    def weighted(v):
        slacks=list(outer_slacks(s,alpha,h,v))
        assert all(slacks[i][0]==name for i,name,w in terms)
        return sum(slacks[i][1]*w for i,_,w in terms)
    n=int(4/h)+1
    cap=min(s.speed,F("4.5"))
    maxs=[cap]*n+[4*cap]*n
    vec=[F(0)]*(2*n)
    const=weighted(vec)
    maximum=const
    for j,upper in enumerate(maxs):
        vec[j]=upper
        maximum+=max(F(0),weighted(vec)-const)
        vec[j]=F(0)
    assert maximum<0 and -maximum==F(p["proof_gap"])


def main():
    from braking import Situation
    catalog=json.loads((HERE/"certificates.json").read_text())
    count=0
    for cohort,case,s in inputs():
        def decimal(t):
            return F(str(t))
        def body(o):
            return None if o is None else tuple(map(decimal,o))
        s=Situation(decimal(s.speed),body(s.entrant),body(s.leader),body(s.follower))
        for a in (0.,.5):
            p=catalog[f"{cohort}/{case}/{a}"]
            if p:
                checker=audit_witness if "brakes" in p else audit_impossible
                checker(s,decimal(a),F(p["step"]),p)
                count+=1
    with (HERE/"physical-results"/"outcomes.csv").open(encoding="utf-8") as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==62 and all(r["status"]=="observed" and r["collisions"]==r["teleports"]=="0" for r in rows)
    print(f"{count} exact certificates independently replayed; {len(rows)} native outcomes verified")


if __name__=="__main__":
    main()
