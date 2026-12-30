"""round.py K N : drafts with judge K-1 and noisy copies of it, c1 plays N games, refits on every game so far -> jK.npy"""
from jx import *;from arena import play;import sys,time
k=int(sys.argv[1]);N=int(sys.argv[2]);nl=U[:,0]>0;fill=np.load('/tmp/w/fill.npy')
def data(upto):
    Xs=[feats(json.load(open('/tmp/w/tr_cards.json')))];z=np.load('/tmp/w/tr.npz');A=[z['a']];BB=[z['b']];W=[outs('/tmp/w/tr.out.*.npz',len(z['a']))]
    for r in range(1,upto+1):
        off=sum(map(len,Xs));C=[cards(p) for p in json.load(open(f'/tmp/w/rd{r}.json'))];Xs.append(feats(C));z=np.load(f'/tmp/w/rd{r}.npz');A.append(z['a']+off);BB.append(z['b']+off);W.append(outs(f'/tmp/w/rd{r}.out.*.npz',len(z['a'])))
    X,a,b,w=np.concatenate(Xs),*map(np.concatenate,(A,BB,W));g=np.isfinite(w);return X,a[g],b[g],w[g]
if __name__=='__main__':
    rng=np.random.default_rng(1000+k);X,a,b,w=data(k-1);j=Judge(np.load(f'/tmp/w/j{k-1}.npy'));L,sd=post(j,X,a,b);fs=[]
    for i in range(6):
        jj=j if i<2 else sample(j,L,sd,rng);f=f'/tmp/w/rd{k}.s{i}.json';export(jj,f,12,1,1,float(np.quantile(jj.v[nl],.35)),fill);fs.append('judge:'+f)
    R=draft(f'/tmp/drd{k}',200000+k*1000,120,[fs[0],fs[2],fs[3],fs[4],fs[5],K,'committed','signals'],[fs[0],fs[2],fs[4],'best23'])
    P=[r['path'] for r in R];tr=json.load(open('/tmp/w/tr.json'))[:3000];n=len(P);dk=P+tr
    aa=rng.integers(0,n,N);bb=np.where(rng.random(N)<.5,rng.integers(0,n,N),n+rng.integers(0,3000,N));print('decks',n,flush=True)
    t=time.time();play(f'rd{k}',dk,aa,bb,rng.integers(1,2**60,N));print('s',round(time.time()-t))
    X,a,b,w=data(k);J=train(X,a,b,w,3e-3*min(1,60000/len(w))**0);np.save(f'/tmp/w/j{k}.npy',J.t);print('games',len(w),'old v new judge card values r',np.corrcoef(j.v,J.v)[0,1].round(3))
