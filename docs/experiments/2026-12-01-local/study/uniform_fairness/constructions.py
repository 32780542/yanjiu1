"""Integer witnesses for several uniform, monotone M -> N -> M transports."""
from collections import Counter
import csv
from pathlib import Path

HERE=Path(__file__).resolve().parent


def verify(paths,m,n,k):
    """Check nonnegative integer routes, all three margins, total and maximum."""
    assert len(paths)==k
    assert all(type(v) is int for path in paths for v in path)
    assert all(0<=j<n and j<=i<m and j<=e<m for i,j,e in paths)
    dims=(m,n,m)
    for t,width in enumerate(dims):
        assert Counter(row[t] for row in paths)=={i:k//width for i in range(width)}
    burdens=[i+e-2*j for i,j,e in paths]
    assert sum(burdens)==k*(m-n)
    return max(burdens)


def blocks(q,n):
    """One car per start lane, with identical total load for all cars."""
    return [(j+t*n,j,j+(q-1-t)*n) for j in range(n) for t in range(q)]


def extend(paths,m,n):
    """Add N outside lanes; preserve per-start-lane multiplicity and add N to the cap."""
    r=len(paths)//m
    return [(i,j,k+n) for i,j,k in paths]+[(m+j,j,j) for j in range(n) for _ in range(r)]


def dilate(paths,g):
    """Replace each lane by g lanes; keep the within-block index on each route."""
    return [(g*i+s,g*j+s,g*k+s) for i,j,k in paths for s in range(g)]


def insert_one(q,n):
    """Minimal lcm-size plan for M=q*N+1, with maximum at most M-N+1."""
    rows=blocks(q,n)
    ret=[]
    for t in range(n):
        ret.extend((i+int(i>=t),j,k+int(k>=t)) for i,j,k in rows)
        ret.append((t,t,t))
    return ret


def remove_one(q,n):
    """Minimal lcm-size plan for M=q*N-1, q>=3."""
    if q<3:
        raise ValueError('the deleted path must have both ends outside the retained N lanes')
    rows=blocks(q,n)
    ret=[]
    for t in range(n):
        a,b=t+n,t+(q-2)*n
        for i,j,k in rows:
            if i!=a:
                ret.append((i-int(i>a),j,k-int(k>b)))
    return ret


# For each middle j, entry u gives the number on (j+u, j, j+d-u).
SMALL_CONSTANT={
    (7,3):((3,1,0,0,3),(2,0,2,0,3),(3,1,0,0,3)),
    (8,3):((3,2,0,0,0,3),(1,0,1,3,0,3),(3,2,0,0,0,3)),
    (10,4):((2,0,1,0,0,0,2),(2,0,0,1,0,0,2),
            (1,0,0,2,0,0,2),(2,1,0,0,0,0,2)),
}


def small_constant(m,n):
    return [(j+u,j,j+(m-n)-u) for j,row in enumerate(SMALL_CONSTANT[m,n])
            for u,mult in enumerate(row) for _ in range(mult)]


def weighted_capacity(weights,n,cap):
    """Maximal two-end weight per middle lane for the proposed integer cap."""
    m=len(weights)
    return [max(weights[i]+weights[k] for i in range(j,m) for k in range(j,m)
                if i+k-2*j<=cap) for j in range(n)]


def read_counterexample():
    with (HERE/'routes_15_12.csv').open(encoding='utf-8') as f:
        return [(int(r['start']),int(r['middle']),int(r['end'])) for r in csv.DictReader(f)]
