"""which form of the judge predicts best? trained on tr (60k games); tested on people's held-out decks (sp_fdn) and on decks of other drafters (g, g2)"""
from lib import *
F=json.load(open('facts.json'));ch=json.load(open('champ.json'))
L17={k:v['gih_wr'] for k,v in json.load(open('/home/user/gorge/draft/limited/pickbot/ratings/FDN.json'))['cards'].items()}
C=json.load(open('tr_cards.json'));z=np.load('tr.npz');w=outs('tr.out.*.npz',len(z['a']))
names=sorted(k for k in F if k not in B);ix={k:i for i,k in enumerate(names)};nb=len(names)
def z_(d): 
    a=np.array([d.get(k,np.nan) for k in names],float);a=(a-np.nanmean(a))/np.nanstd(a);return np.nan_to_num(a)
P17=z_(L17);PCH=z_({k:v['dv'] for k,v in ch.items()})
def struct(c):
    s=[F[k] for k,q in c.items() for _ in range(q) if k not in B];nl=[f for f in s if not f['land']];lands=sum(c.get(b,0) for b in B)+sum(f['land'] for f in s)
    cre=sum(f['cre'] for f in nl);mv=np.array([f['mv'] for f in nl]) if nl else np.zeros(1)
    pip=np.sum([f['pips'] for f in nl],0) if nl else np.zeros(5);ncol=(pip>0).sum();off=1-np.sort(pip)[-2:].sum()/max(pip.sum(),1)
    bas=np.array([c.get(b,0) for b in B]);need=pip/max(pip.sum(),1);mis=np.abs(need-bas/max(bas.sum(),1)).sum()
    b=[(mv<=1).sum(),(mv==2).sum(),(mv==3).sum(),(mv==4).sum(),(mv==5).sum(),(mv>=6).sum()]
    o=[abs(lands-17),max(0,16-lands),max(0,lands-17),cre/5,((cre-15)/5)**2,mv.mean(),(mv.mean()-3)**2,ncol-2,off*5,mis]+[x/3 for x in b]+[(x/3)**2 for x in b]
    return np.array(o,float)
def cv(c):
    v=np.zeros(nb)
    for k,q in c.items():
        if k in ix: v[ix[k]]=q
    return v
if __name__=='__main__':
    def feats(cs): return np.stack([cv(c) for c in cs]),np.stack([struct(c) for c in cs])
    X,S=feats(C);sc=S.std(0)+1e-9
    ok=np.isfinite(w);a,b=z['a'][ok],z['b'][ok];Y=w[ok]
    T={}
    for nm,js,npz,o in(('people','g.json','sp_fdn.npz','sp_fdn.out.*.npz'),('g','g.json','g.npz','g.out.*.npz'),('g2','g2.json','g2.npz','g2.out.*.npz')):
        cs=[cards(p) for p in json.load(open(js))];q=np.load(npz,allow_pickle=True);T[nm]=(feats(cs),q['a'],q['b'],outs(o,len(q['a'])),q['A'] if 'A' in q else None,list(q['names']) if 'names' in q else None)
    def rep(tag,use,prior,lamc,lams):
        def M(x,s): 
            p=[x]
            if 'p' in use: p.append((x@np.stack([P17,PCH],1)))
            if 's' in use: p.append(s/sc)
            return np.concatenate(p,1)
        A=M(X,S);lam=np.full(A.shape[1],lams,np.float32);lam[:nb]=lamc
        t=fit(A[a]-A[b],Y,lam);out=[]
        for nm,((x,s),qa,qb,qw,arm,ns) in T.items():
            m=M(x,s);sco=m@t;g=np.isfinite(qw);p=1/(1+np.exp(-(sco[qa]-sco[qb])))
            ll=-(qw*np.log(p)+(1-qw)*np.log(1-p))[g].mean()
            u=np.unique(qa);d=np.array([np.nanmean(qw[qa==i]) for i in u]);var=d.var(ddof=1);tr=var-(d*(1-d)).mean()/15
            out.append(f'{nm} r={np.corrcoef(sco[u],d)[0,1]/(tr/var)**.5:.3f} ll={ll:.4f}')
            if ns: out.append(' '.join(f'{100*np.nanmean(qw[arm==k]):.0f}/{100*p[arm==k].mean():.0f}' for k in range(len(ns))))
        print(tag,lamc,lams,' | '.join(out),flush=True)
        return t
    for lc in(1e-4,3e-4,1e-3,3e-3): rep('cards',' ',0,lc,1e-5)
    for lc in(3e-4,1e-3,3e-3): rep('cards+prior','p',0,lc,1e-6)
    for lc in(3e-4,1e-3,3e-3): rep('cards+prior+struct','ps',0,lc,1e-5)
    rep('cards+struct','s',0,1e-3,1e-5)
