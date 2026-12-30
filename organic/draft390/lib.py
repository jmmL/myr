import json,numpy as np,glob,torch
torch.set_num_threads(4)
B=('Plains','Island','Swamp','Mountain','Forest')
def outs(pat,n):
    w=np.full(n,np.nan)
    for f in glob.glob(pat): y=np.load(f);w[y['i']]=y['w']
    return w
def cards(p):
    o={}
    for c in json.load(open(p))['cards']: o[c['name']]=o.get(c['name'],0)+c['count']
    return o
def fit(D,Y,lam,prior=None,it=300):
    """logistic: Y~sigmoid(D@(prior+t)); ridge lam (vector or number) on t"""
    D=torch.tensor(D,dtype=torch.float32);Y=torch.tensor(Y,dtype=torch.float32);p=torch.zeros(D.shape[1]) if prior is None else torch.tensor(prior,dtype=torch.float32)
    lam=torch.as_tensor(lam,dtype=torch.float32);t=torch.zeros(D.shape[1],requires_grad=True);o=torch.optim.LBFGS([t],max_iter=it,line_search_fn='strong_wolfe')
    def f():
        o.zero_grad();L=torch.nn.functional.binary_cross_entropy_with_logits(D@(p+t),Y)+(lam*t**2).sum();L.backward();return L
    o.step(f);return (p+t.detach()).numpy()
