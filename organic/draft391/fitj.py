"""391: fit the deck judge on c1's games: value per card, deck shape, outside ratings as a start, and pair terms (low rank)"""
import glob, json, numpy as np, torch, sys
from simlib import *
torch.set_num_threads(int(os.environ.get('TH', 4)))
def shape_t(s, bas):
    n = s[:, 0].clamp(min=1); L = s[:, 1] + bas; cre = s[:, 2]; mv = s[:, 3] / n; pip = s[:, 4:9]; ps = pip.sort(-1).values; tot = pip.sum(-1).clamp(min=1); b = s[:, 9:15] / 3
    o = [(L - 17).abs(), (16 - L).clamp(min=0), (L - 17).clamp(min=0), cre / 5, ((cre - 15) / 5) ** 2, mv, (mv - 3) ** 2, (pip > 0).sum(-1).float() - 2, 5 * (1 - ps[:, -2:].sum(-1) / tot), 5 * ps[:, -2] / tot]
    return torch.cat([torch.stack(o, -1), b, b * b], -1)
def counts(t, decks):
    X = np.zeros((len(decks), t.n), np.float32)
    for i, c in enumerate(decks):
        for k, q in c.items(): X[i, t.ix[k]] = q
    return X
def feats(t, X):
    X = torch.as_tensor(X); nb = t.nb; return X[:, :nb], shape_t(X[:, :nb] @ torch.tensor(t.u[:nb], dtype=torch.float32), X[:, nb:].sum(1))
def fit(t, X, a, b, Y, prior=None, lam=3e-3, K=0, lamp=3e-3, it=150, seed=0, W=None):
    """returns v, w, e, kw (own squares folded into v)"""
    C, S = feats(t, X); mu, sd = S.mean(0), S.std(0) + 1e-6; Sn = (S - mu) / sd; a = torch.as_tensor(a); b = torch.as_tensor(b); Y = torch.as_tensor(Y, dtype=torch.float32); nb = t.nb
    PR = torch.zeros(nb, 0) if prior is None else torch.tensor(prior, dtype=torch.float32); CP = C @ PR; g = torch.Generator().manual_seed(seed)
    p = [torch.zeros(nb), torch.zeros(PR.shape[1]), torch.zeros(22)] + ([torch.randn(nb, K, generator=g) * .02] if K else []); p = [x.requires_grad_() for x in p]; kw = torch.tensor([1., -1.] * (K // 2)) if K else None
    def score(q):
        s = C @ q[0] + CP @ q[1] + Sn @ q[2]
        if K: s = s + (((C @ q[3]) ** 2 - C @ q[3] ** 2) * kw).sum(1) / 2
        return s
    w = 1 if W is None else torch.as_tensor(W, dtype=torch.float32)
    o = torch.optim.LBFGS(p, max_iter=it, line_search_fn='strong_wolfe', history_size=20)
    def f():
        o.zero_grad(); s = score(p); l = (torch.nn.functional.binary_cross_entropy_with_logits(s[a] - s[b], Y, reduction='none') * w).mean() + lam * (p[0] ** 2).sum() + 1e-5 * (p[2] ** 2).sum()
        if K: l = l + lamp * (p[3] ** 2).sum()
        l.backward(); return l
    o.step(f); q = [x.detach() for x in p]; v = q[0] + PR @ q[1]; e = None
    if K: v = v - ((q[3] ** 2) * kw).sum(1) / 2; e = np.zeros((t.n, K)); e[:nb] = q[3].numpy()
    return v.numpy().astype(float), (q[2] / sd).numpy().astype(float), e, None if not K else (kw / 2).numpy().astype(float)
def score_X(t, X, m):
    v, w, e, kw = m; C, S = feats(t, X); s = C.numpy() @ v[:t.nb] + S.numpy() @ w
    return s if e is None else s + ((C.numpy() @ e[:t.nb]) ** 2) @ kw
def ratings(t, tuned='/tmp/w/champ.json', gih='/home/user/gorge/draft/limited/pickbot/ratings/FDN.json'):
    def z(d): a = np.array([d.get(k, np.nan) for k in t.names[:t.nb]], float); return np.nan_to_num((a - np.nanmean(a)) / np.nanstd(a))
    return np.stack([z({k: v['gih_wr'] for k, v in json.load(open(gih))['cards'].items()}), z({k: v['dv'] for k, v in json.load(open(tuned)).items()})], 1)
def outs(pat, n):
    w = np.full(n, np.nan)
    for f in glob.glob(pat): y = np.load(f); w[y['i']] = y['w']
    return w
def ll(s, a, b, Y): d = s[a] - s[b]; return float(np.mean(np.logaddexp(0, -d) * Y + np.logaddexp(0, d) * (1 - Y)))
if __name__ == '__main__':
    t = Table('/tmp/w/fdn_facts.json'); X = counts(t, json.load(open('/tmp/w/t0_cards.json'))); z = np.load('/tmp/w/t0.npz'); w = outs('/tmp/w/out/t0.*.npz', len(z['a'])); g = np.isfinite(w); a, b, Y = z['a'][g], z['b'][g], w[g]; print('games', len(Y))
    ho = np.random.default_rng(0).random(len(X)) < .15; tr = ~ho[a] & ~ho[b]; te = ~tr; dr = te & (a < 8000) & (b < 8000); PR = ratings(t)
    for nm, k in (('linear no ratings', dict(lam=2e-3)), ('linear', dict(prior=PR, lam=6e-4)), ('linear', dict(prior=PR, lam=2e-3)), ('linear', dict(prior=PR, lam=5e-3)), ('pairs', dict(prior=PR, lam=2e-3, K=8, lamp=1e-2)), ('pairs', dict(prior=PR, lam=2e-3, K=8, lamp=5e-3)), ('pairs', dict(prior=PR, lam=2e-3, K=8, lamp=2e-3))):
        m = fit(t, X, a[tr], b[tr], Y[tr], **k); s = score_X(t, X, m); print(nm, {x: y for x, y in k.items() if x != 'prior'}, 'held-out loss', round(ll(s, a[te], b[te], Y[te]), 5), 'drafter decks only', round(ll(s, a[dr], b[dr], Y[dr]), 5), 'train', round(ll(s, a[tr], b[tr], Y[tr]), 5), flush=True)
    print('coin', np.log(2))
