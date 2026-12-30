import json,time;from simlib import *
t=Table('/tmp/w/facts.json');a=StageA(t,'/tmp/w/j3.json');pk=t.packs('/tmp/w/p1000');T=time.time();p=draft_a(t,a,pk);print('draft s',time.time()-T)
R=[json.loads(l) for l in open('/tmp/dsm/chunk-0000/decks.jsonl')];same=np.array([[t.names[x] for x in p[i] if x>=0]==R[i]['pool'] for i in range(800)]);print('pools the same',same.mean());i=int(np.argmin(same));print([(x,y) for x,y in zip([t.names[x] for x in p[i] if x>=0],R[i]['pool']) if x!=y][:3])
j=Judge(t,a.v,a.w);G=np.array([[t.ix[x] for x in r['pool']] for r in R],np.int16);T=time.time();sc,on,bas=j.build(G,lands=False);print('build ms each',(time.time()-T)/.8);ok=0
for i,r in enumerate(R):
    c={}
    for x in r['cards']: c[x['name']]=c.get(x['name'],0)+x['count']
    ok+=c==names_deck(t,G[i],on[i],bas[i])
print('decks the same',ok/800)
