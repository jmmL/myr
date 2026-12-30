"""391 first training games: 8,000 people's training decks and 8,000 decks of eight kinds of drafter; random pairs, c1 both sides"""
import json,gzip,csv,subprocess,numpy as np
from pathlib import Path
import deck_lists as D
rng=np.random.default_rng(391);J=json.load(open('j3.json'));vs=['judge:/tmp/w/j3.json'];v=np.array([c['v'] for c in J['cards'].values()]);print('value sd',v.std())
for i in range(5):
    q=json.loads(json.dumps(J))
    for c in q['cards'].values(): c['v']+=float(rng.normal()*(.05+.03*i))
    q['beta']=float(rng.choice([6,12,20]));json.dump(q,open(f'n{i}.json','w'));vs.append(f'judge:/tmp/w/n{i}.json')
vs+=['committed','knob:cfm=8;bias=G3/B-2/R-2;sig=2+r=/tmp/w/champ.json#dv']
bs=[vs[0],vs[2],vs[4],'best23']
subprocess.run(['/tmp/draftres_new','-set','FDN','-seats','8','-pods','1200','-seed','3910000','-out','/tmp/d391_0','-variants',','.join(vs),'-builders',','.join(bs),'-dplay','none'],cwd='/home/user/gorge',check=True)
X=[json.loads(l) for l in open('/tmp/d391_0/chunk-0000/decks.jsonl')];P=[];C=[]
for i in rng.permutation(len(X))[:8000]:
    d=X[i];c={}
    for k in d['cards']: c[k['name']]=c.get(k['name'],0)+k['count']
    P.append(f"/tmp/d391_0/chunk-0000/decks/{d['id']}.json");C.append(c)
out=Path('/tmp/w/hu');out.mkdir(exist_ok=True)
R=[r for r in csv.DictReader(gzip.open('/home/user/private-repo/organic/pools/bo1-dec27/fdn.tsv.gz','rt'),delimiter='\t') if r['split']=='train' and r['build']=='0']
for i in rng.permutation(len(R))[:8000]:
    r=R[i];c=D.parse(r['cards']);p=out/(r['deck']+'.json');D.write_deck(p,r['deck'],c);P.append(str(p));C.append(c)
n=160000;json.dump(P,open('t0.json','w'));json.dump(C,open('t0_cards.json','w'));np.savez('t0.npz',a=rng.integers(0,16000,n),b=rng.integers(0,16000,n),s=rng.integers(1,2**60,n));print(len(R),'ok')
