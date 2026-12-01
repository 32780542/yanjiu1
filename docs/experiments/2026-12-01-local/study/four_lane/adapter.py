"""Adapt lane cardinality and parity bands while reusing the frozen SUMO and decision code."""
from contextlib import ExitStack
from functools import lru_cache
from itertools import combinations
from pathlib import Path
import random
import subprocess
import sys
from unittest.mock import patch
import xml.etree.ElementTree as ET

HERE=Path(__file__).resolve().parent
LOCAL=HERE.parents[1]
sys.path[:0]=[str(LOCAL/"corridor"),str(LOCAL/"corridor/cropped"),str(LOCAL)]
import run as runner
import crop_policy
import policy
import road
from noa import native_rules as rules


def quotas(k,m):
    q,extra=divmod(k,m)
    order=(*range(0,m,2),*range(1,m,2))
    return tuple(q+(i in order[:extra]) for i in range(m))


@lru_cache(maxsize=256)
def bands(k,m,clipped):
    phases=(tuple(range(0,m,2)),tuple(range(1,m,2)))
    options=set()
    for start in (range(2) if m==2 or clipped else (0,)):
        first=phases[start]
        size=min(k,len(first))
        for count in (range(1,size+1) if clipped else (size,)):
            for head in combinations(first,count):
                filled=tuple((j,0) for j in head)
                h=1
                while len(filled)<k:
                    phase=phases[(start+h)%2]
                    left=k-len(filled)
                    if left<=len(phase):
                        for tail in combinations(phase,left):
                            options.add(filled+tuple((j,h) for j in tail))
                        break
                    filled+=tuple((j,h) for j in phase)
                    h+=1
                else:
                    options.add(filled)
    return tuple(sorted(options))


def baseline(ego,peers,own,view):
    own.lanes=max(own.lanes or view.lanes_here,view.lanes_here)
    command,own.native=rules.decide(ego,peers,own.native,"transform",drop_x=view.closure_x,
        lane_count=view.lanes_here,downstream=view.lanes_here<own.lanes)
    return command


def tape(m,k,spacing,seed,kind):
    rng=random.Random(seed)
    counts=[k//m]*m
    if kind=="uneven":
        while True:
            counts=[0]*m
            for _ in range(k):
                counts[rng.randrange(m)]+=1
            if len(set(counts))>1 and max(counts)<=10:
                break
    rows=[]
    for layer in range(max(counts)):
        for lane,n in enumerate(counts):
            if layer<n:
                x=425-layer*spacing-(lane%2)*spacing/2+rng.uniform(-4,4)
                rows.append(dict(vehicle_id=f"v{len(rows)}",lane=lane,x=round(x,4),
                    requested_s=0.,speed=round(rng.uniform(26.8,29.4),4)))
    return sorted(rows,key=lambda v:-v["x"])


def build(directory,edges):
    n=runner.n
    nodes,links,segments=(ET.Element(name) for name in ("nodes","connections","edges"))
    for i,x in enumerate([e[1] for e in edges]+[edges[-1][2]]):
        ET.SubElement(nodes,"node",id=f"j{i}",x=str(x),y="0",type="priority",radius="0")
    for i,(name,x0,x1,m) in enumerate(edges):
        e=ET.SubElement(segments,"edge",{"id":name,"from":f"j{i}","to":f"j{i+1}","speed":"33.3",
            "width":"3.3","spreadType":"center","numLanes":str(m),"length":str(x1-x0)})
        for j in range(m):
            y=(j+.5)*n.LANE_WIDTH
            ET.SubElement(e,"lane",index=str(j),shape=f"{x0},{y} {x1},{y}",width="3.3")
        if i:
            for j in range(min(m,edges[i-1][3])):
                ET.SubElement(links,"connection",{"from":edges[i-1][0],"to":name,"fromLane":str(j),"toLane":str(j)})
    for obj,name in ((nodes,"nodes"),(segments,"edges"),(links,"connections")):
        n._write_xml(directory/(name+".xml"),obj)
    out=directory/"corridor.net.xml"
    cmd=[n.binary("netconvert"),"-n","nodes.xml","-e","edges.xml","-x","connections.xml",
         "-o",out.name,"--no-internal-links","--offset.disable-normalization","--junctions.corner-detail","0"]
    subprocess.run(cmd,cwd=directory,capture_output=True,check=True,timeout=60,env=n.tool_env())
    net=ET.parse(out)
    expected={(a[0],b[0],j,j) for a,b in zip(edges,edges[1:]) for j in range(min(a[3],b[3]))}
    assert {(c.get("from"),c.get("to"),int(c.get("fromLane")),int(c.get("toLane")))
            for c in net.findall("connection")}==expected
    for name,x0,x1,m in edges:
        lanes=net.findall(f"./edge[@id='{name}']/lane")
        assert len(lanes)==m
        for j,lane in enumerate(lanes):
            pts=[tuple(map(float,p.split(","))) for p in lane.get("shape").split()]
            assert pts[0][0]==x0 and pts[-1][0]==x1 and all(abs(y-(j+.5)*n.LANE_WIDTH)<.02 for x,y in pts)
    return out


class OfflineRecorder:
    """All cohort scoring uses runner's world-coordinate trajectory after the run."""
    def __init__(self,*unused): pass
    def tick(self,*unused): pass
    def summarize(self): return {"first_1s_shape":{}}


def run(m,k,spacing,seed,kind,mode,directory,original=False):
    rows=tape(m,k,spacing,seed,kind)
    changes=[(runner,"demand",lambda case,s:rows)]
    if not original:
        edges=tuple((name,x,y,m if name!="neck" else m-1) for name,x,y,_ in road.EDGES)
        changes.extend([(road,"EDGES",edges),(runner,"EDGES",edges),(runner,"build",lambda p:build(p,edges)),
                        (runner,"Recorder",OfflineRecorder),(policy,"balanced",quotas),
                        (crop_policy,"templates",bands),(runner,"baseline",baseline)])
    if mode=="cropped":
        changes.append((runner,"matched",crop_policy.decide))
    with ExitStack() as ctx:
        for module,name,value in changes:
            ctx.enter_context(patch.object(module,name,value))
        return runner.run(mode,"four_lane",seed,directory)
