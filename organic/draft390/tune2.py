from jx import *;import sys
from concurrent.futures import ThreadPoolExecutor as T
j=Judge(np.load(sys.argv[1]));H=[cards(p) for p in json.load(open('g.json'))[300:1500]];fl=j.deck(H).mean();nl=U[:,0]>0;fill=np.load('fill.npy')
def one(a):
    i,(b,o,s,p)=a;f=f'/tmp/w/jt{i}.json';export(j,f,b,o,s,float(np.quantile(j.v[nl],p)),fill)
    R=draft(f'/tmp/dt{i}',5000,80,['judge:'+f,K],['judge:'+f]);d=np.array([j.deck([cards(r['path'])])[0] for r in R]);v=np.array([r['variant']==K for r in R])
    return f'beta {b} open {o} shape {s} par {p}: drafter {sg(d[~v]-fl).mean():.1f} tuned bot {sg(d[v]-fl).mean():.1f}'
G=eval(sys.argv[2])
with T(4) as t: print('\n'.join(t.map(one,enumerate(G))))
