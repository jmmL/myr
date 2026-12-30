"""export a judge for the Go drafter; run drafts"""
from jl import *;import subprocess,os
def post(j,X,a,b,lamc=3e-3,lams=1e-5):
    """covariance of the weights (Laplace)"""
    sd=X.std(0)+1e-9;sd[:nb]=1;D=(X[a]-X[b])/sd;p=1/(1+np.exp(-D@(j.t*sd)));lam=np.full(len(sd),lams);lam[:nb]=lamc
    P=(D*(p*(1-p))[:,None]).T@D+2*len(D)*np.diag(lam);L=np.linalg.cholesky(np.linalg.inv(P));return L,sd
def sample(j,L,sd,rng,k=1.): return Judge(j.t+k*(L@rng.normal(size=len(sd)))/sd)
def export(j,path,beta=3,opn=5,sw=1.,par=None,fill=None):
    nl=U[:,0]>0
    if fill is None: fill=np.array([1,0,.68,2.9,.27,.27,.27,.27,.27,.09,.3,.26,.17,.11,.07])
    if par is None: par=float(np.quantile(j.v[nl],.45))
    json.dump(dict(cards={k:dict(v=float(j.v[i]),u=U[i].tolist()) for k,i in ix.items()},shape=j.w.tolist(),filler=list(map(float,fill)),par=par,beta=beta,open=opn,shape_weight=sw),open(path,'w'))
def draft(out,seed,pods,variants,builders,exe='/tmp/draftres2'):
    subprocess.run(['rm','-rf',out]);r=subprocess.run([exe,'-set','FDN','-seats','8','-pods',str(pods),'-seed',str(seed),'-out',out,'-variants',','.join(variants),'-builders',','.join(builders),'-dplay','none'],cwd='/home/user/gorge',capture_output=True,text=True)
    if r.returncode: print(r.stderr[-800:]);raise SystemExit
    R=[json.loads(l) for l in open(out+'/chunk-0000/decks.jsonl')]
    for x in R: x['path']=f"{out}/chunk-0000/decks/{x['id']}.json"
    return R
K='knob:cfm=8;bias=G3/B-2/R-2;sig=2+r=/tmp/w/champ.json#dv'
sg=lambda x:100/(1+np.exp(-x))
