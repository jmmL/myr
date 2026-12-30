"""arena(tag, {arm:[deck paths]}, field paths, games, seed): c1 plays both sides on 4 cores; returns per-deck win rates (arm i's deck k meets the same opponents and seeds)"""
import json,numpy as np,subprocess,os
from lib import outs
def play(tag,decks,a,b,s,sh=4):
    json.dump(decks,open(f'/tmp/w/{tag}.json','w'));np.savez(f'/tmp/w/{tag}.npz',a=a,b=b,s=s)
    subprocess.run(['bash','-c',f'. /tmp/w/env.sh;cd /home/user/private-repo;rm -f /tmp/w/{tag}.out.*;for k in 0 1 2 3; do python3 /tmp/w/play.py /tmp/w/{tag}.json /tmp/w/{tag}.npz /tmp/w/{tag}.out $k 4 >/tmp/w/{tag}.log.$k 2>&1 & done; wait'],check=True)
    w=outs(f'/tmp/w/{tag}.out.*.npz',len(a));print(tag,'games',len(a),'refused',int(np.isnan(w).sum()),flush=True);return w
def arena(tag,arms,field,g,seed):
    rng=np.random.default_rng(seed);n=max(map(len,arms.values()));opp=rng.integers(0,len(field),(n,g));sd=rng.integers(1,2**60,(n,g));decks=list(field);A=[]
    for k,(nm,p) in enumerate(arms.items()):
        for i,d in enumerate(p): decks.append(d);A+=[(len(decks)-1,opp[i,j],sd[i,j],k,i) for j in range(g)]
    A=np.array(A)[rng.permutation(len(A))];w=play(tag,decks,A[:,0],A[:,1],A[:,2]);np.savez(f'/tmp/w/{tag}.arm.npz',A=A,names=list(arms))
    return {nm:np.array([np.nanmean(w[(A[:,3]==k)&(A[:,4]==i)]) for i in range(len(p))]) for k,(nm,p) in enumerate(arms.items())}
def show(T,cl,base=None):
    """cl: pod of each deck, for the ranges"""
    f=lambda d:(100*d.mean(),196*np.std([d[cl==c].sum()/len(d) for c in np.unique(cl)],ddof=1)*len(np.unique(cl))**.5)
    for nm,d in T.items():
        m,e=f(d);x=''
        if base and nm!=base and len(d)==len(T[base]): y=f(d-T[base]);x=f' v {base}: {y[0]:+.1f} +-{y[1]:.1f}'
        print(f'{nm:34s} {m:.1f} +-{e:.1f}{x}',flush=True)
