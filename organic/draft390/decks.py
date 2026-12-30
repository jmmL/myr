"""held-out human decks from the lists of 25 Dec -> /tmp/w/hum_{set}.json (paths) and .npz with players' win-rate group"""
import sys,json,gzip,csv,numpy as np
from pathlib import Path
import deck_lists as D
st,n=sys.argv[1],int(sys.argv[2]); out=Path(f'/tmp/w/hum_{st}'); out.mkdir(exist_ok=True)
R=[r for r in csv.DictReader(gzip.open(f'/home/user/private-repo/organic/pools/bo1-dec25/{st}.tsv.gz','rt'),delimiter='\t') if r['split']!='train' and r['old_eval']=='0' and r['build']=='0']
rng=np.random.default_rng(5); R=[R[i] for i in rng.permutation(len(R))[:n]]
P=[]
for r in R:
    p=out/(r['deck']+'.json'); D.write_deck(p,r['deck'],D.parse(r['cards'])); P.append(str(p))
json.dump(P,open(f'/tmp/w/hum_{st}.json','w')); np.savez(f'/tmp/w/hum_{st}.npz',wr=np.array([r['wr'] for r in R])); print(st,len(P),{w:sum(r['wr']==w for r in R) for w in sorted({r['wr'] for r in R})})
