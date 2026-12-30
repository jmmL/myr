"""391: a small pick network that looks at each card on offer the same way (no card numbers go in, so it can move to another set), and PPO against a deck judge.
It starts as an exact copy of 390's drafter: score = sharpness x 390's score + network, whose last layer starts at zero."""
import time, sys, copy
import torch, torch.nn as nn
from simlib import *
torch.set_num_threads(TH); NG, NC = 15, 23
class Net(nn.Module):
    def __init__(s, h=64):
        super().__init__(); s.c = nn.Sequential(nn.Linear(NG + NC, h), nn.ReLU(), nn.Linear(h, h), nn.ReLU()); s.p = nn.Sequential(nn.Linear(2 * h, h), nn.ReLU(), nn.Linear(h, 1)); s.v = nn.Sequential(nn.Linear(h + NG, h), nn.ReLU(), nn.Linear(h, 1)); s.cv = nn.Sequential(nn.Linear(NG + NC, h), nn.ReLU()); s.tau = nn.Parameter(torch.tensor(4.))
        nn.init.zeros_(s.p[2].weight); nn.init.zeros_(s.p[2].bias)
    def pooled(s, f, g, c):
        """f over the cards really there; also its mean per pack"""
        i, k = (c[:, :, 21] > 0).nonzero(as_tuple=True); e = f(torch.cat([g[i], c[i, k]], 1)); q = torch.zeros(len(g), e.shape[1]).index_add(0, i, e); return i, k, e, q / torch.bincount(i, minlength=len(g))[:, None]
    def forward(s, g, c):
        i, k, e, q = s.pooled(s.c, g, c); z = s.p(torch.cat([e, q[i]], 1))[:, 0]; return torch.full(c.shape[:2], -1e9).index_put((i, k), s.tau * c[i, k, 0] + z)
    def value(s, g, c): return s.v(torch.cat([s.pooled(s.cv, g, c)[3], g], 1))[:, 0]
def inputs(a, d, ops):
    t = a.t; pk = np.ascontiguousarray(d.pack, np.int16); G = np.zeros((d.S, NG), np.float32); C = np.zeros((d.S, 16, NC), np.float32); D_ = ct.c_double
    L.feats(d.S, 48, 16, d.k, d.size, P(d.picks), P(pk), P(ops), t.n, P(t.u), P(a.v), P(a.w), P(t.mask), P(t.land), P(t.lcol), P(a.fill), D_(a.par), D_(a.beta), D_(a.open), D_(a.sw), a.e.shape[1], P(a.e), P(a.kw), P(G), P(C), TH); return G, C
def run(a, packs, net=None, seats=None, sample=False, keep=False, gen=None, base=None):
    """net picks where seats says (default all), 390's drafter (base, default a) elsewhere. a also gives the net's inputs"""
    d = Drafts(packs); base = base or a; op, ob = np.zeros((d.S, 6)), np.zeros((d.S, 6)); K = ([], [], [], []); r = np.arange(d.S)
    if seats is None: seats = np.full(d.S, net is not None)
    while d.k < d.T:
        pk = d.pack.copy(); pin = d.pin; slot = np.zeros(d.S, np.int64); late = pin >= 2 and d.size - pin >= 3
        if not seats.all():
            slot = base.scores(d.picks, pk, ob).argmax(1)
            if late: ob[:, :5] += base.best(pk); ob[:, 5] += 1
        if seats.any():
            G, C = inputs(a, d, op); g, c = torch.from_numpy(G[seats]), torch.from_numpy(C[seats])
            with torch.no_grad():
                lp = net(g, c).log_softmax(1); s = torch.multinomial(lp.exp(), 1, generator=gen)[:, 0] if sample else lp.argmax(1)
            slot[seats] = s.numpy()
            if keep: K[0].append(g); K[1].append(c); K[2].append(s); K[3].append(lp.gather(1, s[:, None])[:, 0])
            if late: op[:, :5] += a.best(pk); op[:, 5] += 1
        d.take(slot)
    return (d.picks, K) if keep else d.picks
def deal(lib, pods, rng): return lib[rng.integers(0, len(lib), (pods, 24))].reshape(pods, 8, 3, 16)
def improve(a, net, judge, lib, rng, secs, pods=128, lr=1e-3, ent=.003, epochs=3, mb=4096, share=0., check=None, every=20, clip=.2, mix=0., base=None, lam=.95, log=print):
    """PPO. Reward: the judge's score of the deck built from the seat's own picks, + share x (table mean - own). mix: part of the tables with 390's drafter in every other seat"""
    o = torch.optim.Adam(net.parameters(), lr); gen = torch.Generator().manual_seed(int(rng.integers(1 << 31))); T0 = time.time(); mean = None; i = 0
    while (el := time.time() - T0) < secs:
        fr = max(.05, min(1, 2 * (1 - el / secs)));
        for q in o.param_groups: q['lr'] = lr * fr
        seats = np.ones(pods * 8, bool)
        if mix: seats = ~np.logical_and(np.repeat(rng.random(pods) < mix, 8), np.tile(np.arange(8) % 2 == 1, pods))
        p, K = run(a, deal(lib, pods, rng), net, seats=seats, sample=True, keep=True, gen=gen, base=base); T = len(K[0]); sc = judge.build(p)[0]; r = sc + share * (sc.reshape(-1, 8).mean(1).repeat(8) - sc); r = r[seats]
        mean = r.mean() if mean is None else mean; S = len(r); G, C, A, LP = (torch.cat(k) for k in K); R = torch.tensor((r - mean) * 4, dtype=torch.float32)
        with torch.no_grad(): V = net.value(G, C).view(T, S)
        adv, g = torch.zeros(T, S), torch.zeros(S)
        for k in reversed(range(T)): g = (R - V[k]) if k == T - 1 else V[k + 1] - V[k] + lam * g; adv[k] = g
        ret = (adv + V).view(-1); W = ((adv - adv.mean()) / (adv.std() + 1e-6)).view(-1); kl = 0; nk = 0; n = C[:, :, 21].sum(1); u_ = (n > 1).float(); warm = i < 5
        for _ in range(epochs):
            for j in torch.randperm(len(G)).split(mb):
                vl = ((net.value(G[j], C[j]) - ret[j]) ** 2).mean(); l = vl
                if not warm:
                    lp = net(G[j], C[j]).log_softmax(1); q = lp.gather(1, A[j][:, None])[:, 0]; ra = (q - LP[j]).exp(); H = -(lp.exp() * lp.clamp(min=-50)).sum(1); l = vl - (torch.minimum(ra * W[j], ra.clamp(1 - clip, 1 + clip) * W[j]) * u_[j]).mean() - ent * fr * (H * u_[j]).mean(); kl += float((LP[j] - q).detach().mean()); nk += 1
                o.zero_grad(); l.backward(); nn.utils.clip_grad_norm_(net.parameters(), .5); o.step()
        if i % every == 0: log(f'{i} t{time.time()-T0:.0f} reward {sc.mean():.4f} kl {kl/max(nk,1):.4f} tau {float(net.tau.detach()):.2f} explained {1-float(((V.view(-1)-ret)**2).mean()/ret.var()):.2f}', check(net) if check else '', flush=True)
        i += 1
    if check: log('end', i, check(net), flush=True)
    return net
def checker(a, base, judges, dev, lands=True):
    """greedy network v 390's drafter, both with the judge's builder: at a table of its own kind, alone among seven, and 4 v 4"""
    S = len(dev) * 8; one = np.arange(S) % 8 == np.repeat(np.arange(len(dev)) % 8, 8); half = (np.arange(S) + np.repeat(np.arange(len(dev)), 8)) % 2 == 0; b0 = run(base, dev); B0 = [j.build(b0, lands)[0] for j in judges]
    def f(net):
        o = []
        for nm, s in (('own', None), ('alone', one), ('half', half)):
            p = run(a, dev, net, seats=s, base=base); m = slice(None) if s is None else s; o.append(nm + ' ' + '/'.join('%+.4f' % (j.build(p, lands)[0][m] - b[m]).mean() for j, b in zip(judges, B0)))
        return ' '.join(o)
    return f
