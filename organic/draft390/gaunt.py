import json,numpy as np
H=json.load(open('/tmp/w/hum_fdn.json')); R=[json.loads(l) for l in open('/tmp/dr_b/chunk-0000/decks.jsonl')]
C='+r=/tmp/w/champ.json#dv'; K='knob:cfm=8;bias=G3/B-2/R-2;sig=2'+C
arms={'random':('random','best23'),'17lands ratings':('committed','best23'),'17lands+signals':('signals','best23'),'champion':(K,'best23'+C),'champion picks, plain build':(K,'best23')}
decks=list(H); lab=['x']*len(H); pod=[-1]*len(H); arm={'human':list(range(240))}
for n,(v,b) in arms.items():
    arm[n]=[]
    for r in R:
        if r['variant']==v and r['builder']==b: arm[n].append(len(decks)); decks.append(f"/tmp/dr_b/chunk-0000/decks/{r['id']}.json"); pod.append(r['pod'])
    print(n,len(arm[n]))
g=16; rng=np.random.default_rng(11); opp=rng.integers(300,1500,(240,g)); sd=rng.integers(1,2**60,(240,g))
a=[];b=[];s=[];A=[];D=[]
for k,(n,ix) in enumerate(arm.items()):
    for i,d in enumerate(ix[:240]):
        for j in range(g): a.append(d);b.append(opp[i,j]);s.append(sd[i,j]);A.append(k);D.append(i)
p=rng.permutation(len(a)); a,b,s,A,D=[np.array(x)[p] for x in (a,b,s,A,D)]
json.dump(decks,open('/tmp/w/g.json','w')); np.savez('/tmp/w/g.npz',a=a,b=b,s=s,A=A,D=D,names=list(arm),pod=np.array(pod)); print(len(a))
# human spread, both sets: 600 decks x 16
for st in('fdn','mh3'):
    a=np.repeat(np.arange(600),16);b=rng.integers(600,1500,9600);s=rng.integers(1,2**60,9600);p=rng.permutation(9600);np.savez(f'/tmp/w/sp_{st}.npz',a=a[p],b=b[p],s=s[p])
