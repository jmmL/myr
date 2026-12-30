"""286. Screen whole-plan rankings before exporting sibling examples."""
import hashlib
import json
from collections import Counter
import numpy as np
from .common import SETS, interval, decks, sha, read
from .play import paired, stream_pairs
import time

QUOTA={"train":1024,"dev":128,"test":256}


def agreement(event):
    x=event["scores"]
    if not x or len(x)!=32:
        raise ValueError("incomplete teacher check")
    a,b=event["q"]
    return float(.5+.5*np.sign((a-b)*sum(x)))


def label(x,s,split,row):
    rng=np.random.default_rng(x["seed"])
    gaps=[]
    for a,b in zip(x["scores"],x["confirm"],strict=True):
        if not a or not b or len(a)!=32 or len(b)!=32:
            raise ValueError("missing sibling results")
        mean=np.mean(a)
        boot=rng.choice(a,(10000,32)).mean(1)
        if mean*sum(b)<=0 or np.quantile(boot*np.sign(mean),.025)<=0:return None
        gaps.append(float(mean))
    key="|".join(sorted(x["interaction"]))
    bucket=int(hashlib.sha256(key.encode()).hexdigest(),16)%10
    if split!=("test" if bucket<2 else "dev" if bucket==2 else "train"):return None
    order=rng.permutation(2)
    swap=int(rng.integers(2))
    confirm=np.sign(np.sum(x["confirm"],axis=1))[order]*(-1 if swap else 1)
    gap=np.asarray(gaps)[order]*(-1 if swap else 1)
    f=np.asarray(x["features"])[order]
    return dict(set=s,split=split,drafts=row["group"],interaction=key,features=f[:,[swap,1-swap]].tolist(),
        confirmation=confirm.tolist(),gaps=gap.tolist(),reversal=bool(gap[0]*gap[1]<0),seed=x["seed"],step=x["step"],
        plans=x["plans"][::(-1 if swap else 1)],fork=[x["fork"][j] for j in order],deal=x["deal"])


def pilot(out):
    started=time.monotonic()
    counts={}
    for s in SETS:
        rows=paired(out/"trial"/s,s,"dev",16,23101,"siblings",second=True)
        counts[s]=sum(any(label(x,s,"dev",r) is not None for x in r["events"] if x.get("siblings")) for r in rows)
    seconds=time.monotonic()-started
    projected=seconds*sum(QUOTA.values())/max(1,min(counts.values()))
    return dict(counts=counts,projected_seconds=projected,feasible=min(counts.values())>0 and projected<5*3600)


def export(out):
    if not read(out/"pilot.json")["feasible"]:raise ValueError("teacher did not pass")
    counts=Counter()
    target=out/"pairs.jsonl"
    with target.with_suffix(".partial").open("w") as fp:
        for split,n in QUOTA.items():
            for s in SETS:
                quota=n//4
                def full():
                    return all(counts[s,split,r,a]==quota for r in (False,True) for a in (False,True))
                rows=stream_pairs(out/"generation"/s/split,s,split,len(decks(s,split))//2,28604,"siblings",second=True)
                for row in rows:
                    for event in row["events"]:
                        if not event.get("siblings"):continue
                        pair=label(event,s,split,row)
                        if pair is None:continue
                        key=s,split,pair["reversal"],pair["gaps"][0]>0
                        if counts[key]<quota:
                            counts[key]+=1
                            print(json.dumps(pair),file=fp,flush=True)
                            break
                    if full():break
                if not full():raise ValueError(f"unfilled quotas: {counts}")
    target.with_suffix(".partial").replace(target)
    return dict(count=sum(counts.values()),sha256=sha(target))


def run(out,smoke):
    started=time.monotonic()
    acc={}
    for s in SETS:
        need=16 if smoke else 128
        rows=paired(out/"rank"/s,s,"dev" if smoke else "screen",need,28601,"teacher")
        acc[s]=[agreement(x) for row in rows for x in row["events"] if x.get("teacher")][:need]
    rank=interval(acc,28601) if min(map(len,acc.values()))>=2 else None
    report=dict(agreement=rank,roots={s:len(a) for s,a in acc.items()},passed=False,smoke=smoke)
    if smoke:
        rank_time=time.monotonic()-started
        for s in SETS:
            paired(out/"timing"/s,s,"dev",8,28603,"teacher-match")
        report["projected_seconds"]=8*rank_time+(time.monotonic()-started-rank_time)*1500/8
        return report
    if not rank or min(map(len,acc.values()))<128 or min(rank["low"],rank["fdn"],rank["mh3"])<=.5:
        return report
    delta={}
    for s in SETS:
        rows=paired(out/"match"/s,s,"test",1500,28602,"teacher-match")
        delta[s]=[r["score"] for r in rows]
    report["match"]=interval(delta,28602)
    times=[read(p)["nanos"] for p in (out/"match").glob("*/*.done")]
    a,b=np.sum(times,axis=0)
    report["time_ratio"]=float(a/b) if b else None
    report["passed"]=bool(report["match"]["low"]>.5 and b and a<=1.05*b)
    return report
