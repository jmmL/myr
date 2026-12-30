"""did refitting help? judges 0-3, each at a table of its own kind, same packs, dev opponents"""
from jx import *;from arena import *
S={};nl=U[:,0]>0;H=json.load(open('/tmp/w/hum_fdn.json'))[300:1500]
fl=[cards(p) for p in H]
for k in range(4):
    j=Judge(np.load(f'/tmp/w/j{k}.npy'));f=f'/tmp/w/j{k}.json';export(j,f,12,1,1,float(np.quantile(j.v[nl],.35)),np.load('/tmp/w/fill.npy'));R=draft(f'/tmp/dst{k}',630000,30,['judge:'+f],['judge:'+f]);S[f'after round {k}']=[r['path'] for r in R]
    print(k,'judge says',sg(j.deck([cards(r['path']) for r in R])-j.deck(fl).mean()).mean().round(1),flush=True)
T=arena('steps',S,H,16,631);show(T,np.repeat(np.arange(30),8),'after round 0')
