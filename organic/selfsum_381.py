"""selfsum_381.py DIR [v]: known games rebuilt start to finish from rows: how often are the settled answers right when the position itself is rebuilt?"""
import json,sys,glob,collections
from read_381 import answers,score,share
for p in sorted(glob.glob(sys.argv[1]+"/*.jsonl")):
    R=[json.loads(l) for l in open(p) if l.endswith("\n")]; g=collections.defaultdict(list)
    for x in R: g[x["id"]].append(x)
    if not R: print(p,"empty"); continue
    ids={k:i for i,k in enumerate(g)}
    for x in R: x["game"]=ids[x["id"]]; x["full"]=x.get("full",False) and not x.get("loose")
    ok=[x for x in R if x["ok"]]; S=score(ok)
    print(p.split("/")[-1],"games",len(g),"whole",sum(v[-1]["ok"] and v[-1].get("last",False) for v in g.values()),"turns",len(ok),"of",sum(v[0]["of"] for v in g.values()))
    for q in ("what matters","timing","targets"):
        x=S[q]
        print("  ",q,"settled",share(x,lambda d:d["settled"]),"right",share(x,lambda d:d["best"],lambda d:d["settled"]),"best",share(x,lambda d:d["best"]))
    if len(sys.argv)>2:
        for v in g.values():
            x=v[-1]
            if not x["ok"]: print("     ",x["id"],x["k"],"/",x["of"],x.get("full"),x.get("why","")[:150])
        n=0
        for x in ok:
            a=answers(x["truth"]).get("what matters"); L=[answers(l).get("what matters") for l in x["lines"]]
            if x["full"] and len(set(map(str,L)))==1 and L[0]!=a and n<4: n+=1; print("   WRONG",x["id"],x["k"],"true",x["truth"]["ev"],x["truth"].get("blk"),"got",x["lines"][0]["ev"],x["lines"][0].get("blk"))
