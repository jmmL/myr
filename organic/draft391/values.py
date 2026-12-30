"""values.py: card by card, what a card is worth when c1 plays (no 17Lands ratings used) against when people play (people_judge.py). Both in the units of their own spread"""
from people_judge import *
m = np.load(W + 'people_judge.npz'); X, a, b, Y = dataset(3); v0 = fitj.fit(t, X, a, b, Y, lam=270 / len(Y))[0]; H = json.load(open(W + 'fdn_t0_cards.json')); n = X[:, :t.nb].sum(0); ok = n > 300; z = lambda v: (v[:t.nb] - v[:t.nb][ok].mean()) / v[:t.nb][ok].std(); c, p = z(v0), z(m['v']); K = kinds('fdn'); print('cards', ok.sum(), 'correlation', np.corrcoef(c[ok], p[ok])[0, 1], 'sd c1, people', v0[:t.nb][ok].std(), m['v'][:t.nb][ok].std())
ks = sorted({k for x in K.values() for k in x})
for k in ks:
    I = np.array([i for i in range(t.nb) if ok[i] and k in K[t.names[i]]])
    if len(I) > 2: d = p[I] - c[I]; print(f'{k:30s} {len(I):3d}  c1 {c[I].mean():+.2f} people {p[I].mean():+.2f}  people - c1 {d.mean():+.2f} +-{1.96 * d.std(ddof=1) / len(I) ** .5:.2f}')
o = np.argsort(np.where(ok, p - c, 0)); print('c1 too low:', [(t.names[i], round(c[i], 1), round(p[i], 1)) for i in o[::-1][:25]]); print('c1 too high:', [(t.names[i], round(c[i], 1), round(p[i], 1)) for i in o[:25]])
