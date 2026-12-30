"""Swap rule, no judge needed: put a better source in place of a basic land and no play or choice may disappear.
swap.py make PART PARTS OUT.json | swap.py judge OUT.json RES.jsonl     (run at the engine's root, tables in .cards)"""
import sys, json, re, os, glob, collections
ROOT=os.environ.get("ENGINE",".")
LAND=dict(W="Plains",U="Island",B="Swamp",R="Mountain",G="Forest")
DUAL=dict(W="Scoured Barrens",U="Swiftwater Cliffs",B="Jungle Hollow",R="Rugged Highlands",G="Jungle Hollow")
def scripts():
    want=set(open(ROOT+"/dirac/oracle/offerfuzz/cards-mh3.txt").read().split("\n")); out={}
    for f in glob.glob(ROOT+"/.cards/cardsfolder/*/*.txt"):
        t=open(f,errors="replace").read(); m=re.search(r"^Name:(.*)$",t,re.M)
        if m and m.group(1).strip() in want: out[m.group(1).strip()]=t
    return out
def lands(t,k):
    m=re.search(r"^ManaCost:(.*)$",t,re.M); cost=m.group(1).split() if m else []
    if not cost or cost==["no","cost"]: return None
    pips=[];gen=0
    for p in cost:
        if p.isdigit(): gen+=int(p)
        elif p=="X": gen+=1
        else:
            c=[x for x in p if x in LAND]; pips.append(c[0] if c else None)
    cols=[c for c in dict.fromkeys(re.findall(r"\{([WUBRG])",t)+[p for p in pips if p])] or ["G"]
    n=gen+k; return [LAND[p] if p else "Wastes" for p in pips]+[LAND[cols[i%len(cols)]] for i in range(n)]
def make(part,parts):
    out=[];i=0
    for name,t in sorted(scripts().items()):
        i+=1
        if i%parts!=part: continue
        zones=["hand"]+(["graveyard"] if re.search(r"K:(Flashback|Escape|Retrace|Unearth|Embalm|Eternalize)|Graveyard",t) else [])
        for z in zones:
          for k in range(0,4):
            ls=lands(t,k)
            if ls is None or len(ls)>9: continue
            bpips=len([p for p in re.search(r"^ManaCost:(.*)$",t,re.M).group(1).split() if p=="B"])
            for path in (0,1):
                def board(ls,tag):
                    p0={"hand":["Craw Wurm","Strike It Rich"],"battlefield":ls+["Grizzly Bears","Short Sword","Mountain"]+(["Path of Annihilation"] if path else []),"graveyard":["Divination","Pacifism"],"player_counters":[{"kind":"ENERGY","n":4}]}
                    p0[z]=p0[z]+[name]
                    out.append({"name":f"{name}|{z}|{k}|{path}|{tag}","card":name,"seat":0,"prelude":["cast:p0:Strike It Rich"],"setup":{"p0":p0,"p1":{"battlefield":["Hill Giant","Ornithopter"]}}})
                board(ls,"base")
                seen=set()
                for j in (0,len(ls)-1):
                    if j<0 or (ls[j],) in seen: continue
                    seen.add((ls[j],)); c={v:k2 for k2,v in LAND.items()}.get(ls[j])
                    news=(["Eldrazi Ravager"] if c else []) if path else ["Solar Transformer"]+([DUAL[c]] if c else [])+(["Fanatic of Rhonas"] if c=="G" else ["K'rrik, Son of Yawgmoth"] if c=="B" and j<bpips else ["Barbarian Ring"] if c=="R" else [])
                    for new in news: board(ls[:j]+[new]+ls[j+1:],f"{j}:{new}")
    return out
def judge(probes,res):
    res=[json.loads(l) for l in res]
    if [p["name"] for p in probes]!=[r["name"] for r in res]: sys.exit(f"{len(probes)} boards but {len(res)} results, or in another order: payprobe stopped early")
    base=None; bad=collections.OrderedDict(); n=collections.Counter()
    for p,r in zip(probes,res):
        name,z,k,path,tag=p["name"].split("|"); n["boards"]+=1
        if r.get("error"): n["errors"]+=1; bad.setdefault(("error",r["error"][:80],name),[]).append(p["name"]); base=None if tag=="base" else base; continue
        ref0={c["ref"]:c["name"] for c in r["position"]["cards"]}
        lines={}
        for q in r["plays"] or []:
            for ln in q["lines"] or []:
                if ln.get("failed"): bad.setdefault(("failed",q["name"],ln["failed"][:60]),[]).append(p["name"]); continue
                lines[(q["kind"],q["name"],q["ref"],q["mode"],tuple(sorted(a for a in ln["answers"] or () if not a.startswith(("choose:pay","choose:convoke","order")))))]=1
            if q["kind"]=="play": lines[(q["kind"],q["name"],q["ref"],q["mode"],())]=1
        n["lines"]+=len(lines)
        if tag=="base": base=(lines,ref0); continue
        if base is None: continue
        j,new=tag.split(":",1); land=probes and None
        # the ref of the replaced land
        rr=[x for x in ref0 if ref0[x]!=base[1].get(x)]
        plays={x[:4] for x in lines}
        for x in base[0]:
            if new.startswith("K'rrik") and x[1]!=name: continue
            if any(f"#{y}," in a or f"#{y})" in a for a in x[4] for y in rr) or x[2] in rr: continue
            if x not in lines:
                kind="PLAY GONE" if x[:4] not in plays else "choice gone"
                bad.setdefault((kind,x[1],"mode %d"%x[3],new),[]).append((p["name"],x[4]))
    print(dict(n))
    for k,v in sorted(bad.items(),key=lambda kv:str(kv[0])): print(len(v),k,v[0] if len(v)<2 else (v[0],v[-1]))
if __name__=="__main__":
    if sys.argv[1]=="make": o=make(int(sys.argv[2]),int(sys.argv[3])); json.dump(o,open(sys.argv[4],"w")); print(len(o))
    else: judge(json.load(open(sys.argv[2])),open(sys.argv[3]))
