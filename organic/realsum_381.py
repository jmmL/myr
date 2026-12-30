"""realsum_381.py DIR (of SET_PART.jsonl): real games: share of games and turns rebuilt, and why games broke off."""
import json,sys,glob,collections,re,random
from read_381 import answers
for s in("fdn","mh3"):
    g=collections.defaultdict(list)
    for p in glob.glob(f"{sys.argv[1]}/{s}_*.jsonl"):
        for l in open(p):
            if l.endswith("\n"): x=json.loads(l); g[x["id"]].append(x)
    whole=sum(v[-1]["ok"] and v[-1].get("last",False) for v in g.values()); of=sum(v[0]["of"] for v in g.values()); ok=[x for v in g.values() for x in v if x["ok"]]
    S=collections.Counter()
    for x in ok:
        a=[answers(l) for l in x["lines"]]
        if "what matters" in a[0] or any("what matters" in y for y in a):
            S["n"]+=1; S["settled"]+=bool(x.get("full")) and len({str(y.get("what matters")) for y in a})==1
            if x["active"]==0: S["un"]+=1; S["us"]+=bool(x.get("full")) and len({str(y.get("what matters")) for y in a})==1
    why=collections.Counter()
    for v in g.values():
        x=v[-1]
        if not x["ok"]:
            w=x.get("why",""); why["out of time / tries" if not w else "card not in the player's deck or our tables" if w.startswith("no such") else "a recorded play isn't legal there" if w.startswith("not playable") else "the end of the turn differs"]+=1
    print(s,"games",len(g),"whole",whole,"turns",len(ok),"of",of,round(len(ok)/of,3),dict(S),dict(why))
