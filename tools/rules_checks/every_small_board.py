# exhaustive small boards: every multiset of up to K permanents from a list of mana sources, for every focus card
import sys, json, itertools
import os; sys.path.insert(0,os.path.join(os.environ.get('ENGINE','.'),'dirac/support/paycheck'))
import paycheck as p
part,parts=int(sys.argv[2]),int(sys.argv[3]); K=int(sys.argv[4])
SRC=["Plains","Island","Swamp","Forest","Solar Transformer","Worn Powerstone","Fanatic of Rhonas","Path of Annihilation","K'rrik, Son of Yawgmoth","Barbarian Ring","Herigast, Erupting Nullkite","Grizzly Bears"]
PRE=[None,"Strike It Rich","Malevolent Rumble"]
out=[];i=0
ONE={"Fanatic of Rhonas" if 0 else "", "K'rrik, Son of Yawgmoth","Herigast, Erupting Nullkite"}
for f in sorted(set(p.focus())):
  if f in ("Herigast, Erupting Nullkite","Phyrexian Tower"): continue
  for spec_zone in sorted({s.zone for s in p.CARDS[f].specs}):
    if spec_zone=="battlefield": continue
    for k in (range(1,K+1) if len(sys.argv)<6 else (int(sys.argv[5]),)):  # 5th argument: only boards of exactly that many
      for c in itertools.combinations_with_replacement(SRC,k):
        if any(c.count(o)>1 for o in ONE): continue
        for pre in PRE:
          i+=1
          if i%parts!=part: continue
          field=list(c); p0={"hand":[],"battlefield":field,"graveyard":["Craw Wurm","Lightning Bolt"] if spec_zone=="graveyard" else [],"player_counters":[{"kind":"ENERGY","n":2}]}
          p0[spec_zone].append(f)
          q={"name":str(len(out)),"card":f,"seat":0}
          if pre: p0["hand"].append(pre); field+=p.TOKENS[pre]; q["prelude"]=["cast:p0:"+pre]
          q["setup"]={"p0":p0,"p1":{"battlefield":["Hill Giant"]}}
          out.append(q)
json.dump(out,open(sys.argv[1],"w")); print(len(out))
