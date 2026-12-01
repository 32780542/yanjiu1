"""First-direction certification across finite anonymous completions of a view."""
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from operator import index
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from lane_assignment import optimal_targets_for, solve_lanes


def compositions(total, length):
    if length == 1:
        yield (total,)
        return
    for first in range(total+1):
        for tail in compositions(total-first,length-1):
            yield (first,*tail)


def profiles(n, physical_lanes, open_order, mode):
    """Fixed tail priority, or any placement of the balanced integer remainder."""
    layers, extra = divmod(n,len(open_order))
    tails = (open_order[:extra],) if mode == 'fixed' else combinations(open_order,extra)
    for tail in tails:
        yield tuple(layers + int(k in tail) if k in open_order else 0 for k in range(physical_lanes))


@lru_cache(maxsize=65536)
def full_actions(counts, ego, open_order, mode):
    source = tuple(k for k,q in enumerate(counts) for _ in range(q))
    best = None
    actions = set()
    for profile in profiles(len(source),len(counts),open_order,mode):
        plan = solve_lanes(source,profile)
        score = plan.total,plan.maximum,plan.repeaters
        if best is None or score < best:
            best = score
            actions.clear()
        if score == best:
            goals = optimal_targets_for(source,profile,source.index(ego))
            actions.update((b>ego)-(b<ego) for b in goals)
    return tuple(sorted(actions))


@dataclass(frozen=True)
class Certificate:
    # None denotes unknown cardinality bound. Empty common denotes proved conflict.
    common: tuple[int,...] | None
    possible: tuple[int,...] | None
    forced: int | None
    world_count: int
    # First world and subsequent worlds which strictly shrink its intersection.
    witnesses: tuple


@lru_cache(maxsize=8192)
def _certificate(seen, ego, open_order, h_max, mode):
    if h_max is None:
        return Certificate(None,None,None,0,())
    common = None
    possible = set()
    witnesses = []
    worlds = 0
    for h in range(h_max+1):
        for extra in compositions(h,len(seen)):
            counts = tuple(a+b for a,b in zip(seen,extra))
            choices = full_actions(counts,ego,open_order,mode)
            new = set(choices) if common is None else common.intersection(choices)
            if common is None or new != common:
                witnesses.append((extra,choices))
            common = new
            possible.update(choices)
            worlds += 1
    return Certificate(tuple(sorted(common)),tuple(sorted(possible)),
                       next(iter(possible)) if len(possible)==1 else None,worlds,tuple(witnesses))


def certify(observed_counts, ego_lane, open_order, max_hidden, *, mode='fixed'):
    """All physical lanes are possible origins. No runtime/road lookup or input IDs.

    open_order lists physically aligned destination lanes and their fixed bonus
    slot priority. In 'free' mode optimize over all balanced tail placements.
    A common action may use a different matching in each completed world.
    """
    seen = tuple(map(index,observed_counts))
    ego = index(ego_lane)
    dest = tuple(map(index,open_order))
    h = None if max_hidden is None else index(max_hidden)
    if (not seen or min(seen)<0 or not 0<=ego<len(seen) or seen[ego]==0
            or not dest or len(set(dest))!=len(dest) or not set(dest)<=set(range(len(seen)))
            or mode not in ('fixed','free') or (h is not None and h<0)):
        raise ValueError('invalid visible lane counts, ego, open lanes, tail rule or hidden bound')
    return _certificate(seen,ego,dest,h,mode)
