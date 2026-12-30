"""read_388.py FILES: the table of the Landscape test. Points = win chance x 100, changed way minus base: positive = NOT playing the Landscape is better."""
import sys,json,collections,numpy as np
L=int(__import__('os').environ.get('LIMIT',4)); G=[json.loads(x) for f in sys.argv[1:] for x in open(f)]
G=[g for g in G if g['over']]; n=len(G); print(n,'games,',sum(g['sec'] for g in G)/n,'s a game; bad deals',sum(p.get('bad',0) for g in G for p in g['pos'] or []))
c=collections.Counter(); a=collections.Counter(); nt=collections.Counter()
for g in G:
    for s,o,l,m,nn in g['choice'] or []: o=min(o,8); c[o]+=1; a[o]+=l; nt[o]+=nn
for o in sorted(c): print(f' own turn {o}: both on the menu {c[o]/2/n:.3f} a player a game, Landscape chosen {a[o]/c[o]:.1%}, network alone would {nt[o]/c[o]:.1%}')
rng=np.random.default_rng(1)
def show(name,f,z=2.394):
    x=[];cnt=0   # one value a game: the sum over both players / 2
    for g in G:
        v=0
        for s in (0,1):
            for q in f([p for p in g['pos'] or [] if p['seat']==s and p['w']['base']['r']]): v+=q;cnt+=1
        x.append(100*v/2)
    x=np.array(x);b=x[rng.integers(0,n,(4000,n))].mean(1) if n<20000 else x.mean()+rng.normal(size=4000)*x.std()/n**.5
    lo,hi=np.percentile(b,[2.5,97.5]);sl,sh=np.percentile(b,[100*(1-.98333)/2,100*(1+.98333)/2])
    print(f'{name:44s} {cnt/2/n:.3f}/game  {x.mean():+.2f} points a game (95% {lo:+.2f} to {hi:+.2f}; strict {sl:+.2f} to {sh:+.2f})  each time {x.sum()*2/max(cnt,1):+.2f}  sd {x.std():.1f}')
    return x
d=lambda p,w:np.mean(p['w'][w]['r'])-np.mean(p['w']['base']['r'])
show('RULE A turns 1-4, whole rule',lambda P:[d(P[0],'rule')] if P else [])
show('RULE B turns 2-4, whole rule',lambda P:[d(q[0],'rule')] if (q:=[p for p in P if p['own']>1]) else [])
show('RULE C turn 1 only',lambda P:[d(p,'once') for p in P if p['own']==1])
for t in range(1,L+1): show(f'  one swap, own turn {t}',lambda P:[d(p,'once') for p in P if p['own']==t])
def pick(P):   # both halves in turn: chosen on one, valued on the other
    o=[]
    for p in P:
        if p['own']>L: continue
        x=np.array(p['w']['once']['r'])-np.array(p['w']['base']['r'])
        a,b=x[::2].mean(),x[1::2].mean(); o.append(((a>=.05)*b+(b>=.05)*a)/2)
    return o
show('single turns picked on half the deals',pick)
for nm,ok in (('network agrees with the Landscape',True),('search overruled the network',False)): show('  one swap, '+nm,lambda P:[d(p,'once') for p in P if p['net']==ok])
P=[p for g in G for p in g['pos'] or [] if p['w']['base']['r']]
for t in range(1,L+1):
    q=[p for p in P if p['own']==t]
    if q:
        k=np.concatenate([p['w']['base']['crack'] for p in q]); print(f' own turn {t}: cracked the same turn {np.mean(k==t):.0%}, next {np.mean(k==t+1):.0%}, never {np.mean(k==0):.0%}; spells to turn {L}: base',*(f"{w} {np.mean([np.mean(p['w'][w]['casts']) for p in q]):.2f}" for w in ('base','once','rule')), f"odds of a Landscape {np.mean([p['p'] for p in q]):.2f}")
v=[]
for p in P:
    x=100*(np.array(p['w']['once']['r'])-np.array(p['w']['base']['r'])); a,b=x[::2].mean(),x[1::2].mean(); v+=[b]*int(a>=5)+[a]*int(b>=5)
if v: print(f'the other land 5+ points better on half the deals: {len(v)/2/len(P):.1%} of {len(P)} positions; worth {np.mean(v):+.2f} on the other half')
