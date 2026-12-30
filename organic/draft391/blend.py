"""blend.py: drafting for c1 and for people at once. The judge that drives picks and build = (1-x) c1's judge + x k people's judge (fitted on one half of people's drafts);
decks are scored by c1's judge and by a people's judge fitted on the OTHER half, against the strong person's own deck from the same packs."""
from people_judge import *
def blend(x, j, pm, k=2.):
    b = Judge(t, (1 - x) * j.v + x * k * np.pad(pm[0], (0, 5)), (1 - x) * j.w + x * k * pm[1], j.e, j.kw * (1 - x)); return b
if __name__ == '__main__':
    H = humans.load(); tr = rows(H, lambda r: r['split'] == 'train'); half = np.random.default_rng(4).random(len(tr[0])) < .5; n = tr[1].sum() / 2 + tr[2].sum() / 2; pa, pb = (fit_people(*[x[k] for x in tr], 300 / n) for k in (half, ~half)); np.savez(W + 'people_half.npz', av=pa[0], aw=pa[1], bv=pb[0], bw=pb[1]); j = load(3); J = (j.v[:t.nb], j.w, j.e, j.kw)
    rng = np.random.default_rng(39100); ix = {x: i for i, x in enumerate(H['ids'])}; st = [r for r in lists(lambda r: r['old_eval'] == '1') if r['draft'] in ix]; use = [st[i] for i in rng.permutation(len(st))][:1200]; i = np.array([ix[r['draft']] for r in use]); P_, K_ = H['packs'][i], H['picks'][i]; A = json.load(open(W + 'cmp_decks.json')); D = {k: A['packs: ' + k] for k in ('person', 'new', 'mtgda, our builder')}
    for x in (0, .25, .5, .75, 1): b = blend(x, j, pa); D[f'blend {x}'] = decks_of(b, play(Replay(P_, K_, True), [Ours(drafter(b, fill))]))
    json.dump(D, open(W + 'blend_decks.json', 'w')); P0 = None
    for q, dk in D.items(): X = fitj.counts(t, dk); s, c = fitj.score_X(t, X, pb), fitj.score_X(t, X, J); P0 = P0 or (s.mean(), c.mean()); G = (X @ t.u[:, 4:9]) ; print(f"{q:22s} people judge (other half) {s.mean()-P0[0]:+.3f}   c1 judge {c.mean()-P0[1]:+.3f}")
