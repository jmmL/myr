from jl import *;import sys,time,os
C=json.load(open('tr_cards.json'));z=np.load('tr.npz');w=outs('tr.out.*.npz',len(z['a']));ok=np.isfinite(w);X=feats(C)
H=[cards(p) for p in json.load(open('g.json'))[:1500]];HX=feats(H);q=np.load('sp_fdn.npz');qw=outs('sp_fdn.out.*.npz',9600);d=np.array([np.nanmean(qw[q['a']==i]) for i in range(600)]);tr=1-(d*(1-d)).mean()/15/d.var(ddof=1)
J={}
for l in(3e-3,1e-2,3e-2):
    j=J[l]=train(X,z['a'][ok],z['b'][ok],w[ok],l);print(l,'r people',(np.corrcoef(HX[:600]@j.t,d)[0,1]/tr**.5).round(3))
j=J[3e-3];np.save('j0.npy',j.t);print('struct',dict(zip('dL L< L> cre cre2 mv mv2 ncol off second'.split(),j.w[:10].round(3))),'buckets',j.w[10:].round(2));o=np.argsort(-j.v);print([names[i] for i in o[:12]],[names[i] for i in o[-6:]])
field=(HX[300:1500]@j.t).mean()
R=[json.loads(l) for l in open('/tmp/dr_b/chunk-0000/decks.jsonl')];K='knob:cfm=8;bias=G3/B-2/R-2;sig=2+r=/tmp/w/champ.json#dv'
R=[r for r in R if r['variant']==K and r['builder']=='best23'];t0=time.time();new=[j.build(r['pool']) for r in R];print(len(R),'built s',round(time.time()-t0,1))
sg=lambda x:100/(1+np.exp(-x));print('judge: plain',sg(j.deck([cards(f"/tmp/dr_b/chunk-0000/decks/{r['id']}.json") for r in R])-field).mean().round(1),'judge-built',sg(np.array([a for a,_ in new])-field).mean().round(1))
S=np.array([[sum(q for k,q in d.items() if k in B),sum(q for k,q in d.items() if k in F and F[k]['cre'])] for _,d in new]);print('basics, creatures',S.mean(0))
os.makedirs('b0',exist_ok=True)
for r,(_,d) in zip(R,new): write(f'/tmp/w/b0/{r["id"]}.json',r['id'],d)
json.dump([r['id'] for r in R],open('b0.json','w'));print(new[0])
