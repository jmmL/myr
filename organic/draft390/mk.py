import sys,json,gzip,csv,numpy as np
from pathlib import Path
import deck_lists as D
rng=np.random.default_rng(21); out=Path('/tmp/w/tr'); out.mkdir(exist_ok=True); P=[];C=[]
R=[r for r in csv.DictReader(gzip.open('/home/user/private-repo/organic/pools/bo1-dec25/fdn.tsv.gz','rt'),delimiter='\t') if r['split']=='train' and r['build']=='0']
for i in rng.permutation(len(R))[:3000]:
    r=R[i];c=D.parse(r['cards']);p=out/(r['deck']+'.json');D.write_deck(p,r['deck'],c);P.append(str(p));C.append(c)
X=[json.loads(l) for l in open('/tmp/dr_c/chunk-0000/decks.jsonl')]
for i in rng.permutation(len(X))[:3000]:
    d=X[i];P.append(f"/tmp/dr_c/chunk-0000/decks/{d['id']}.json");C.append({c['name']:c['count'] for c in json.load(open(P[-1]))['cards']})
n=60000;a=rng.integers(0,6000,n);b=rng.integers(0,6000,n);json.dump(P,open('/tmp/w/tr.json','w'));json.dump(C,open('/tmp/w/tr_cards.json','w'))
np.savez('/tmp/w/tr.npz',a=a,b=b,s=rng.integers(1,2**60,n));print(len(X),n)
