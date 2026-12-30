import numpy as np
for st in('mh3','fdn'):
    try: z=np.load(f'/tmp/w/sp_{st}.npz'); w=np.full(9600,np.nan); [w.__setitem__(y['i'],y['w']) for y in (np.load(f'/tmp/w/sp_{st}.out.{k}.npz') for k in range(4))]
    except FileNotFoundError: continue
    wr=np.load(f'/tmp/w/hum_{st}.npz')['wr'].astype(float)[:600]; d=np.array([np.nanmean(w[z['a']==i]) for i in range(600)]); n=np.array([np.isfinite(w[z['a']==i]).sum() for i in range(600)])
    v=d.var(ddof=1)-np.nanmean(d*(1-d)/(n-1)); print(st,'games',int(n.sum()),'mean',round(100*d.mean(),1),'spread sd',round(100*max(v,0)**.5,1))
    for lo,hi in((0,.5),(.5,.56),(.56,1)):
        m=(wr>=lo)&(wr<hi); print('  players',lo,hi,int(m.sum()),'decks',round(100*d[m].mean(),1),'+-',round(196*d[m].std()/m.sum()**.5,1))
