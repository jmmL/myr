import numpy as np,sys
def load(o,n):
    w=np.full(n,np.nan)
    for k in range(4):
        z=np.load(f'{o}.{k}.npz'); w[z['i']]=z['w']
    return w
z=np.load('/tmp/w/g2.npz',allow_pickle=True); w=load('/tmp/w/g2.out',len(z['a'])); print('refused',np.isnan(w).sum())
T={}
for k,n in enumerate(z['names']):
    m=(z['A']==k)&np.isfinite(w); d=np.array([w[m&(z['D']==i)].mean() for i in range(240) if (m&(z['D']==i)).any()]); T[n]=d
    pod=z['pod'][z['a'][m]]
    if pod.max()>=0:
        c=np.array([w[m][pod==p].mean() for p in np.unique(pod)]); se=c.std(ddof=1)/len(c)**.5
    else: se=d.std(ddof=1)/len(d)**.5
    v=d.var(ddof=1)-(d*(1-d)).mean()/15
    print(f'{n:30s} {100*d.mean():.1f} +-{196*se:.1f}  games {m.sum()} true spread between decks (sd) {100*max(v,0)**.5:.1f}')
