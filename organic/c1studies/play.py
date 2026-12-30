"""Run a fixed set of independent, seat-swapped deals in an isolated engine process."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from .common import ROOT, config, decks, deck_info, read, sha


def worker(batch):
    sys.path.insert(0,str(ROOT/"organic"))
    from env import Env
    log=Path(batch["path"])
    log.unlink(missing_ok=True)
    ex=batch["extra"]
    n=min(int(os.environ.get("CORES",1)),len(batch["deals"]))
    env=Env(batch["paths"],batch=n*(1+ex["playout_rows"]),deals=batch["deals"],
            workers=n,max_decisions=4000,extra=dict(ex,fork_log=str(log)))
    try:
        env.bind_search()
        obs=env.search_reset()
        while (obs["end_game"]>=0).any():
            obs=env.search_step()
        st=env.stats()
        print(json.dumps(st.get("PoSeatNanos",[0,0])),file=sys.stderr)
        Path(str(log)+".time").write_text(json.dumps(st.get("PoSeatNanos",[0,0])))
        if st.get("Panics") or st.get("PoStalls"):
            raise ValueError("engine error or stall")
    finally:
        env.close()


def paired(*args,**kwargs):
    return list(stream_pairs(*args,**kwargs))


def stream_pairs(out,s,split,n,seed,mode,second=False,rule="",arm="",target=None,raw=False,reps=32):
    out=Path(out).resolve()
    out.mkdir(parents=True,exist_ok=True)
    paths=decks(s,split)
    rng=np.random.default_rng([seed, int(s=="mh3")])
    selected=[paths[j] for j in rng.choice(len(paths),2*n,replace=False)]
    groups=[deck_info(x)["draft"] for x in selected]
    if len(set(groups))!=len(groups):
        raise ValueError("reused draft")
    extra=config(s,second)
    if raw:
        extra.update(playout=0,opp_playout=0,playout_rows=0,open_rule=["",""],bottom_rule=["",""],
                     look_ext=[False,False],playout_look_tau=[0.,0.])
    if target:
        extra["go_net"][1]=str(Path(target).resolve())
    ident=dict(mode=mode,split=split,n=n,seed=seed,rule=rule,arm=arm,reps=reps,groups=groups,
               engine=sha(os.environ["ORGANIC_LIB"]),net=[sha(p) for p in extra["go_net"]],
               settings={k:v for k,v in extra.items() if k not in ("open_rule","bottom_rule","opp_belief_pool","opp_belief_pools","go_net")})
    manifest=out/"manifest.json"
    if manifest.exists() and read(manifest)!=ident:
        raise ValueError("different settings on resume")
    manifest.write_text(json.dumps(ident))
    for start in range(0,n,16):
        stop=min(n,start+16)
        deals=[]
        for j in range(stop-start):
            chance=int(rng.integers(1,2**62))
            deals.extend([[2*j,2*j+1,chance,seat] for seat in (0,1)])
        log=out/f"{start}.jsonl"
        mark=log.with_suffix(".done")
        batch=dict(path=str(log),deals=deals,paths=selected[2*start:2*stop],extra=extra)
        if not mark.exists():
            t=time.monotonic()
            subprocess.run([sys.executable,"-m","organic.c1studies.play"],input=json.dumps(batch),text=True,check=True,
                env=dict(os.environ,C1_STUDY=mode,C1_ARM=arm,C1_RULE=rule,C1_REPS=str(reps)))
            mark.write_text(json.dumps(dict(seconds=time.monotonic()-t,hash=sha(log),nanos=read(str(log)+".time"))))
        if read(mark)["hash"]!=sha(log):
            raise ValueError("modified output")
        events=[json.loads(x) for x in log.read_text().splitlines()]
        ends=[x for x in events if x.get("end")]
        if sorted(x["deal"] for x in ends)!=list(range(len(deals))) or any(x["code"] not in (1,2) for x in ends):
            raise ValueError("refused, missing or stopped game")
        if any(x.get("study_interrupted") for x in events):
            raise ValueError("declaration replay changed")
        for j in range(stop-start):
            pair=[x for x in events if x["deal"]//2==j]
            scores=[.5 if x["winner"]<0 else float(x["winner"]==deals[x["deal"]][3]) for x in pair if x.get("end")]
            yield dict(score=sum(scores)/2,group=groups[2*(start+j):2*(start+j+1)],
                             events=[x for x in pair if not x.get("end")],index=start+j)
        print("PROGRESS",s,mode,arm,stop,n,flush=True)


if __name__=="__main__":
    worker(json.load(sys.stdin))
