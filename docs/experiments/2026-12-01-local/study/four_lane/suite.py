"""Run frozen physical tapes in independent SUMO processes; retain specified trajectories."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor,as_completed
from itertools import product
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile,ZIP_DEFLATED

from adapter import HERE,run,quotas,bands,policy,crop_policy
from score_run import score
from two_transitions import cuts,integer_oracle,overlap_bound


def job(spec):
    root,m,k,d,seed,kind,mode,original=spec
    label=f"m{m}_k{k}_d{d}_s{seed}_{kind}_{mode}"+("_old" if original else "")
    with TemporaryDirectory(prefix="sim_",dir=root/"scratch") as temp:
        folder=Path(temp)/"sim"
        run(m,k,d,seed,kind,mode,folder,original=original)
        record=score(folder,m)
        record.update(m=m,k=k,spacing=d,seed=seed,kind=kind,mode=mode,original=original)
        (root/"cases"/(label+".json")).write_text(json.dumps(record,indent=2),encoding="utf-8")
        if m==4 and seed==420101 and (k,d,kind) in ((12,24,"balanced"),(24,40,"uneven")):
            with ZipFile(root/(label+".zip"),"x",compression=ZIP_DEFLATED) as z:
                for name in ("input.json","samples.csv.gz","corridor.net.xml","sumo.log"):
                    z.write(folder/name,name)
    return label


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--workers",type=int,default=6)
    parser.add_argument("--resume",action="store_true")
    args=parser.parse_args()
    out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=args.resume)
    for folder in ("scratch","cases"):
        (out/folder).mkdir(exist_ok=args.resume)
    config=json.loads((HERE/"frozen.json").read_text())["matrix"]
    proofs={}
    for k in config["k"]:
        first=(k//4,)*4
        middle=(k//3,)*3+(0,)
        c=2*cuts(first,middle).cost
        onehop=overlap_bound(first,middle,first)
        unrestricted=integer_oracle(first,middle,first,False)
        assert (c,onehop,unrestricted)==(k,k//6,k//6)
        proofs[k]=dict(minimum_C=c,min_R_when_B_le_2=unrestricted,
                       achievable_one_hop_each_stage=integer_oracle(first,middle,first,True))
    for m in (2,3):
        for k in range(1,49):
            assert quotas(k,m)==policy.balanced(k,m)
            for clip in (False,True):
                assert bands(k,m,clip)==crop_policy.templates(k,m,clip)
    (out/"oracle.json").write_text(json.dumps(proofs,indent=2),encoding="utf-8")
    jobs=[(out,3,12,24,420101,"balanced",mode,old) for mode in config["modes"] for old in (True,False)]
    for k,d,seed,kind,mode in product(config["k"],config["spacing_m"],config["seed"],config["initial"],config["modes"]):
        jobs.append((out,4,k,d,seed,kind,mode,False))
    if args.resume:
        done={tuple(r[k] for k in ("m","k","spacing","seed","kind","mode","original"))
              for p in (out/"cases").glob("*.json") for r in [json.loads(p.read_text())]}
        jobs=[j for j in jobs if j[1:] not in done]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures={pool.submit(job,j):j for j in jobs}
        for f in as_completed(futures):
            print(f.result(),flush=True)
    cases=[json.loads(p.read_text()) for p in sorted((out/"cases").glob("*.json"))]
    assert len(cases)==54
    for mode in config["modes"]:
        subset=[c for c in cases if c["m"]==3 and c["mode"]==mode]
        assert len(subset)==2
        print("3-lane trajectory compatibility",mode,subset[0]["trajectory"]==subset[1]["trajectory"])
    for mode in config["modes"]:
        subset=[c for c in cases if c["m"]==4 and c["mode"]==mode]
        print(mode,len(subset),Counter((c["strict"],c["C"]==c["k"] and c["B"]==2 and c["R"]==c["k"]//6) for c in subset))


if __name__=="__main__":
    os.environ["OPENBLAS_NUM_THREADS"]="1"
    os.environ["OMP_NUM_THREADS"]="1"
    main()
