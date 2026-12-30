"""the deck judge as a function of a deck's card values and summed facts, and a builder that searches a pool for its best deck"""
from lib import *
F=json.load(open('/tmp/w/facts.json'));ch=json.load(open('/tmp/w/champ.json'))
L17={k:v['gih_wr'] for k,v in json.load(open('/home/user/gorge/draft/limited/pickbot/ratings/FDN.json'))['cards'].items()}
names=sorted(k for k in F if k not in B);ix={k:i for i,k in enumerate(names)};nb=len(names)
def z_(d):
    a=np.array([d.get(k,np.nan) for k in names],float);a=(a-np.nanmean(a))/np.nanstd(a);return np.nan_to_num(a)
PR=np.stack([z_(L17),z_({k:v['dv'] for k,v in ch.items()})],1)
# per card: nonland,land,creature,mv,pips*5,buckets*6
def u_(k):
    f=F[k];mv=f['mv'];b=[mv<=1,mv==2,mv==3,mv==4,mv==5,mv>=6]
    return [0,1]+[0]*13 if f['land'] else [1,0,f['cre'],mv]+f['pips']+[float(x) for x in b]
U=np.array([u_(k) for k in names],float);PIP=U[:,4:9];MASK=((PIP>0)*(1<<np.arange(5))).sum(1)


def struct(s,bas):
    """s (...,15) summed facts of the non-basic cards, bas (...) number of basics"""
    n=np.maximum(s[...,0],1);L=s[...,1]+bas;cre=s[...,2];mv=s[...,3]/n;pip=s[...,4:9];ps=np.sort(pip,-1);tot=np.maximum(pip.sum(-1),1);b=s[...,9:15]/3
    o=[abs(L-17),np.maximum(0,16-L),np.maximum(0,L-17),cre/5,((cre-15)/5)**2,mv,(mv-3)**2,(pip>0).sum(-1)-2,5*(1-ps[...,-2:].sum(-1)/tot),5*ps[...,-2]/tot]
    return np.concatenate([np.stack(o,-1),b,b*b],-1)
def cv(c):
    v=np.zeros(nb)
    for k,q in c.items():
        if k in ix: v[ix[k]]=q
    return v
def feats(cs):
    X=np.stack([cv(c) for c in cs]);bas=np.array([sum(c.get(b,0) for b in B) for c in cs]);return np.concatenate([X,X@PR,struct(X@U,bas)],1)
class Judge:
    def __init__(j,t): j.t=t;j.v=t[:nb]+PR@t[nb:nb+2];j.w=t[nb+2:]
    def deck(j,cs): return feats(cs)@j.t
    def build(j,pool,rng=None,top=5,sizes=(22,23,24)):
        """best 40-card deck of a pool: colour pairs by card values, then the best single swap / add / drop until none helps"""
        P=[ix[k] for k in pool if k in ix];P=np.array(P);m=MASK[P];val=j.v[P];ld=U[P,1]>0;best=None
        prs=[]
        for a in range(5):
            for b in range(a+1,5):
                al=(1<<a)|(1<<b);ok=((m&~al)==0)&~ld;q=np.sort(val[ok])[::-1][:23];prs.append((q.sum()-.15*(23-len(q)),al))
        for _,al in sorted(prs,reverse=True)[:top]:
            inp=((m&~al)==0)&~ld;o=np.argsort(-(val-(~inp)*2-ld*9));on=np.zeros(len(P),bool);on[o[:23]]=True
            def sc(S,V): n=S[...,0]+S[...,1];return V+struct(S,40-n)@j.w
            s=U[P[on]].sum(0);v=val[on].sum();cur=sc(s,v)
            for _ in range(40):
                I=np.nonzero(on)[0];O=np.nonzero(~on&~ld)[0];n=len(I);c=[]
                S=s-U[P[I]][:,None]+U[P[O]][None];V=v-val[I][:,None]+val[O][None];q=sc(S,V);k=np.unravel_index(q.argmax(),q.shape);c.append((q[k],I[k[0]],O[k[1]]))
                if n<sizes[-1]: q=sc(s+U[P[O]],v+val[O]);k=q.argmax();c.append((q[k],None,O[k]))
                if n>sizes[0]: q=sc(s-U[P[I]],v-val[I]);k=q.argmax();c.append((q[k],I[k],None))
                g,i,oo=max(c,key=lambda x:x[0])
                if g<=cur+1e-9: break
                cur=g
                if i is not None: on[i]=False;s=s-U[P[i]];v-=val[i]
                if oo is not None: on[oo]=True;s=s+U[P[oo]];v+=val[oo]
            if best is None or cur>best[0]: best=(cur,on.copy(),s.copy())
        cur,on,s=best;d={}
        for k in P[on]: d[names[k]]=d.get(names[k],0)+1
        return cur,basics(d,s)
def basics(d,s):
    pip=s[4:9];n=int(40-s[0]-s[1]);r=pip/max(pip.sum(),1)*n;b=np.floor(r);b[(pip>0)&(b==0)]=1
    while b.sum()<n: b[np.argmax(np.where(pip>0,r-b,-9))]+=1
    while b.sum()>n: b[np.argmax(b)]-=1
    d.update({B[i]:int(b[i]) for i in range(5) if b[i]>0});return d
def write(p,name,d): import deck_lists as D;from pathlib import Path;D.write_deck(Path(p),name,d)
def train(X,a,b,Y,lamc=3e-3,lams=1e-5,Xt=None):
    sd=X.std(0)+1e-9;sd[:nb]=1;lam=np.full(X.shape[1],lams,np.float32);lam[:nb]=lamc;return Judge(fit((X[a]-X[b])/sd,Y,lam)/sd)
