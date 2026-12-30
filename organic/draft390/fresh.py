import json,gzip,csv,numpy as np
from pathlib import Path
import deck_lists as D
out=Path('/tmp/w/hum_final');out.mkdir(exist_ok=True)
R=[r for r in csv.DictReader(gzip.open('/home/user/private-repo/organic/pools/bo1-dec25/fdn.tsv.gz','rt'),delimiter='\t') if r['split']!='train' and r['old_eval']=='0' and r['build']=='0']
rng=np.random.default_rng(5);R=[R[i] for i in rng.permutation(len(R))];used={r['deck'] for r in R[:1500]};old={Path(p).stem for p in json.load(open('/tmp/w/hum_fdn.json'))};print('same first 1500',used==old);P=[]
for r in R[1500:4500]: p=out/(r['deck']+'.json');D.write_deck(p,r['deck'],D.parse(r['cards']));P.append(str(p))
json.dump(P,open('/tmp/w/hum_fdn_final.json','w'));print(len(P))
