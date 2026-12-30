"""golden.py OUT: a small made-up judge with a random network, a few views, and what sim.c and net2.py make of them, for the engine's test"""
from net2 import *
rng = np.random.default_rng(7); torch.manual_seed(7); F = {}
for i in range(40):
    mv = int(rng.integers(1, 7)); p = [0] * 5; p[i % 5] = 1 + int(rng.integers(2)); h = []
    if i % 9 == 4: p = [0] * 5; h = [[i % 5, (i + 2) % 5]]
    F[f'c{i:02d}'] = dict(mv=mv, pips=p, hyb=h, land=False, cre=bool(rng.random() < .6), lcol=0)
for i, l in enumerate((3, 12, 31, 0)): F[f'l{i}'] = dict(mv=0, pips=[0] * 5, land=True, cre=False, lcol=l)
for k, l in zip(B, (1, 2, 4, 8, 16)): F[k] = dict(mv=0, pips=[0] * 5, land=True, cre=False, lcol=l)
json.dump(F, open('/tmp/golden_facts.json', 'w')); t = Table('/tmp/golden_facts.json'); j = Judge(t, rng.normal(size=t.n) * .1, rng.normal(size=22) * .1, rng.normal(size=(t.n, 2)) * .15 * (~t.isb)[:, None], [.5, -.5])
a = object.__new__(StageA); a.t, a.v, a.w, a.e, a.kw = t, j.v, j.w, j.e, j.kw; a.fill = np.array([1, 0, .6, 3, .2, .2, .2, .2, .2, .1, .3, .3, .15, .1, .05]); a.par, a.beta, a.open, a.sw = .01, 12., 1., 1.; a.known = ~t.isb; a.col = t.u[:, 4:9] > 0
n = Net(4); nn.init.normal_(n.p[2].weight, std=1.); T = lambda m: dict(w=m.weight.tolist(), b=m.bias.tolist()); C = {}
for i, c in enumerate(t.names[:t.nb]):
    C[c] = dict(v=j.v[i], u=t.u[i].tolist(), e=j.e[i].tolist())
    if F[c].get('hyb'): C[c]['hybrid'] = [sum(1 << z for z in y) for y in F[c]['hyb']]
    if F[c]['lcol']: C[c]['gives'] = F[c]['lcol']
J = dict(cards=C, shape=j.w.tolist(), filler=a.fill.tolist(), par=a.par, beta=a.beta, open=a.open, shape_weight=a.sw, pair=j.kw.tolist(), lands=True, net=dict(tau=float(n.tau), card=[T(n.c[0]), T(n.c[2])], out=[T(n.p[0]), T(n.p[2])]))
packs = np.full((1, 8, 3, 16), -1, np.int16); packs[..., :10] = rng.integers(0, t.n, (1, 8, 3, 10)); d = Drafts(packs); op = np.zeros((8, 6)); seen = []; V = []
while d.k < d.T:
    G, X = inputs(a, d, op); pk = d.pack.copy(); lo = n(torch.from_numpy(G), torch.from_numpy(X)).detach().numpy(); s = lo.argmax(1); m = pk[0] >= 0; N = lambda q: [t.names[x] for x in q if x >= 0]
    if d.k in (0, 4, 13, 19, 26): V.append(dict(round=d.k // 10 + 1, pick=d.pin + 1, pack=N(pk[0]), picks=N(d.picks[0]), seen=list(seen), seat=G[0].tolist(), cand=X[0][m].tolist(), score=lo[0][m].tolist()))
    if d.pin >= 2 and d.size - d.pin >= 3: op[:, :5] += a.best(pk); op[:, 5] += 1
    seen.append(N(pk[0])); d.take(s)
pool = d.picks[:, :30]; pool = np.concatenate([pool[:2], pool[2:4]], 1); sc, on, bas = j.build(pool); W = [dict(pool=[t.names[x] for x in pool[i]], main=sorted(t.names[x] for x, o in zip(pool[i], on[i]) if o), basics=bas[i].tolist()) for i in range(2)]
R = lambda x: [R(y) for y in x] if isinstance(x, list) else {k: R(y) for k, y in x.items()} if isinstance(x, dict) else float(f'{x:.9g}') if isinstance(x, float) else x
json.dump(R(dict(judge=J, views=V, builds=W)), open(sys.argv[1], 'w')); print(len(V), 'views', [w['basics'] for w in W])
