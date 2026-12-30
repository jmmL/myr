"""gate.py JUDGE.npy TAG SEED [pods] : shared table (4 judge drafters, 4 tuned bots), dev opponents"""
from jx import *;from arena import *;import sys
f=sys.argv[1];tag=sys.argv[2];seed=int(sys.argv[3]);pods=int(sys.argv[4]) if len(sys.argv)>4 else 60
j=Judge(np.load(f));H=json.load(open('hum_fdn.json'))[300:1500];nl=U[:,0]>0;e=f'/tmp/w/{tag}.judge.json';export(j,e,12,1,1,float(np.quantile(j.v[nl],.35)),np.load('fill.npy'))
R=draft(f'/tmp/dg_{tag}',seed,pods,['judge:'+e,K],['judge:'+e,'best23']);g=lambda v,b:[r for r in R if r['variant'].startswith(v) and r['builder'].startswith(b)]
S={'judge picks+build':g('judge','judge'),'judge picks, plain build':g('judge','best23'),'tuned+plain':g('knob','best23'),'tuned picks, judge build':g('knob','judge')}
fl=j.deck([cards(p) for p in H]).mean()
for k,v in S.items(): print(k,len(v),'judge says',sg(j.deck([cards(r['path']) for r in v])-fl).mean().round(1))
T=arena(tag,{k:[r['path'] for r in v] for k,v in S.items()},H,16,seed+1);cl=np.array([r['pod'] for r in S['tuned+plain']])
show(T,cl,'tuned+plain')
