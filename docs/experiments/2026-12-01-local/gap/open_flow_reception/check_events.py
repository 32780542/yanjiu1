"""Small independent fixtures for directed physical completion, safety, and censoring."""
import csv
import gzip
from pathlib import Path
from tempfile import TemporaryDirectory

from observe import label


def check(directory,case,expected):
    p=directory/(case+".csv.gz")
    with gzip.open(p,"wt",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,["t","id","x","y","vy"])
        w.writeheader()
        for tick in range(61):
            t=tick/10
            frac=min(1.,tick/10)
            y=4.95-3.3*frac
            vy=-3.3 if 0<tick<10 else 0.
            if case=="already_moving" and tick==0:
                vy=-.1
            if case=="wrong_direction":
                y=4.95+frac
                vy=1. if tick else 0.
            if case=="no_completion_by_6s":
                y,vy=4.95,0.
            if case=="aborted_to_source" and tick>=3:
                y,vy=4.95,0.
            ex=110.+t*10
            rx=100.+t*10
            if case=="rear_below" and tick==5:
                rx=ex-7.
            if case!="disappears" or tick<6:
                w.writerow(dict(t=t,id="e",x=ex,y=y,vy=vy))
            w.writerow(dict(t=t,id="r",x=rx,y=1.65,vy=0.))
            if case=="other_intervenes":
                w.writerow(dict(t=t,id="z",x=rx+1,y=1.65,vy=0.))
    start=dict(t=0.,r="r",e="e",source=1,target=0,initial_dx=10.)
    r=label(p,[start],{5} if case=="unsafe" else set())[0]
    assert r["outcome"]==expected,(case,r)


if __name__=="__main__":
    with TemporaryDirectory() as path:
        for c,result in (("ok","strict"),("unsafe","centered_but_not_strict"),
                ("rear_below","centered_but_not_strict"),("other_intervenes","centered_but_not_strict"),
                ("disappears","unknown_identity_or_track"),("wrong_direction","wrong_direction"),
                ("already_moving","already_moving"),("no_completion_by_6s","no_completion_by_6s"),
                ("aborted_to_source","aborted_to_source")):
            check(Path(path),c,result)
    print("9 physical scoring fixtures passed")
