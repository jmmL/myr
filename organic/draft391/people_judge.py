"""people_judge.py: does what c1's games say about a deck hold when people play? 17Lands: each draft's match wins and losses, the player's usual win rate, the deck.
(1) people's results against our judge's score of the deck; (2) a judge of the same form fitted on people's results alone, then used on the same-packs decks of compare.py"""
from compare import *; from cards import kinds
def rows(H, keep):
    ix = {x: i for i, x in enumerate(H['ids'])}; R = [r for r in csv.DictReader(gzip.open('/home/user/private-repo/organic/pools/bo1-dec27/' + SET + '.tsv.gz', 'rt'), delimiter='\t') if r['build'] == '0' and r['draft'] in ix and keep(r)]; i = np.array([ix[r['draft']] for r in R]); u = (H['w'][i] + H['l'][i] > 0) & np.isfinite(H['wr'][i]); return fitj.counts(t, [D_.parse(r['cards']) for r, k in zip(R, u) if k]), H['w'][i][u].astype(float), H['l'][i][u].astype(float), np.clip(H['wr'][i][u], .3, .75)
def glm(F, w, l, it=30):
    """binomial regression; returns coefficients and standard errors"""
    b = np.zeros(F.shape[1])
    for _ in range(it): p = 1 / (1 + np.exp(-F @ b)); h = (F * ((w + l) * p * (1 - p))[:, None]).T @ F; b = b + np.linalg.solve(h, F.T @ (w - (w + l) * p))
    return b, np.linalg.inv(h).diagonal() ** .5
def fit_people(X, w, l, wr, lam, K=0, it=200):
    """same form as fitj.fit without pair terms; the player's level goes in as a curve"""
    C, S = fitj.feats(t, X); mu, sd = S.mean(0), S.std(0) + 1e-6; Sn = (S - mu) / sd; w, l = torch.tensor(w, dtype=torch.float32), torch.tensor(l, dtype=torch.float32); q = torch.tensor(np.log(wr / (1 - wr)), dtype=torch.float32); Q = torch.stack([torch.ones_like(q), q, q * q], 1); p = [torch.zeros(t.nb).requires_grad_(), torch.zeros(22).requires_grad_(), torch.zeros(3).requires_grad_()]; o = torch.optim.LBFGS(p, max_iter=it, line_search_fn='strong_wolfe', history_size=20); n = float((w + l).sum())
    def f(): o.zero_grad(); s = C @ p[0] + Sn @ p[1] + Q @ p[2]; L_ = (w * torch.nn.functional.softplus(-s) + l * torch.nn.functional.softplus(s)).sum() / n + lam * (p[0] ** 2).sum() + 1e-5 * (p[1] ** 2).sum(); L_.backward(); return L_
    o.step(f); return p[0].detach().numpy().astype(float), (p[1].detach() / sd).numpy().astype(float), None, None
if __name__ == '__main__':
    H = humans.load(); tr = rows(H, lambda r: r['split'] == 'train'); te = rows(H, lambda r: r['split'] != 'train'); j = load(3); J = (j.v[:t.nb], j.w, j.e, j.kw); print('train drafts', len(tr[0]), 'matches', int(tr[1].sum() + tr[2].sum()), 'test', len(te[0]), int(te[1].sum() + te[2].sum()))
    X, a, b, Y = dataset(3); v0, w0, _, _ = fitj.fit(t, X, a, b, Y, lam=270 / len(Y)); J0 = (v0, w0, None, None); C1 = {'our judge': J, "c1's games only, no 17Lands ratings": J0}
    lg = lambda wr: np.log(wr / (1 - wr))
    for nm, d in (('training drafts', tr), ('held-out drafts', te)):
        for q, m in C1.items(): s = fitj.score_X(t, d[0], m); F = np.stack([np.ones(len(s)), lg(d[3]), s - s.mean()], 1); b_, e_ = glm(F, d[1], d[2]); print(f'{nm:16s} {q:38s} people log-odds per c1 log-odds: {b_[2]:.3f} +-{1.96*e_[2]:.3f}', flush=True)
    best = None; n = tr[1].sum() + tr[2].sum(); r = np.random.default_rng(0).random(len(tr[0])) < .85; sub = lambda k: [x[k] for x in tr]
    for L_ in (30, 100, 300, 1000):
        m = fit_people(*sub(r), L_ / n); d = sub(~r); s = fitj.score_X(t, d[0], m); F = np.stack([np.ones(len(s)), lg(d[3]), s - s.mean()], 1); b_, e_ = glm(F, d[1], d[2]); z_ = b_[2] / e_[2]; print('people judge, ridge', L_, 'slope on unseen training drafts %.2f' % b_[2], 'z %.1f' % z_, flush=True); best = max(best or (0, 0), (z_, L_))
    m = fit_people(*tr, best[1] / n); np.savez('/tmp/w/people_judge.npz', v=m[0], w=m[1]); s = fitj.score_X(t, te[0], m); s2 = fitj.score_X(t, te[0], J0); F = np.stack([np.ones(len(s)), lg(te[3]), s - s.mean(), s2 - s2.mean()], 1); b1, e1 = glm(F[:, :3], te[1], te[2]); b_, e_ = glm(F, te[1], te[2]); print('held-out: people judge slope %.2f +-%.2f; with c1 beside it: people %.2f +-%.2f, c1 %.3f +-%.3f' % (b1[2], 1.96 * e1[2], b_[2], 1.96 * e_[2], b_[3], 1.96 * e_[3]), 'corr of the two', np.corrcoef(s, s2)[0, 1])
    A = json.load(open(W + 'cmp_decks.json')); P0 = None
    for q, dk in A.items():
        if not q.startswith('packs'): continue
        X = fitj.counts(t, dk); s = fitj.score_X(t, X, m); c = fitj.score_X(t, X, J0); P0 = (s, c) if P0 is None else P0; f = lambda x: '%+.3f +-%.3f' % (x.mean(), 1.96 * x.std() / len(x) ** .5); print(f"{q:30s} v the person's deck: people judge {f(s - P0[0])}  c1 judge {f(c - P0[1])}")
