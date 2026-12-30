"""gen_scratch.py GAMES [PODS] (DSET=mh3): the first games with nothing from people. Tables of eight pick at random; each seat has a random colour pair it leans to (one in five leans to nothing) and a random
strength of leaning. The deck: a random pair, 15 to 18 lands, random playable cards of the pool. Same files as gen_mh3.py, so rounds.py goes on from here (SCRATCH=1: no ratings, opponents = bots' decks only)"""
from bots import *
class Rand:
    def __init__(s, rng): s.r = rng
    def start(s, d): s.pair = s.r.integers(0, 10, d.S); s.lean = np.where(s.r.random(d.S) < .2, 0., s.r.uniform(.5, 4, d.S))
    def scores(s, d): c = np.maximum(d.pack, 0); ok = (t.mask[c] >> s.pair[:, None]) & 1; x = s.r.gumbel(size=d.pack.shape) + s.lean[:, None] * ok - 6. * t.isb[c]; return np.where(d.pack >= 0, x, -1e9)
def deck(pool, rng, pair):
    al = [(a, b) for a in range(5) for b in range(a + 1, 5)]; nl = pool[(t.land[pool] == 0)]; q = np.array([((t.mask[nl] >> p) & 1).sum() for p in range(10)]); p = pair if rng.random() < .5 and q[pair] >= 22 else int(np.argmax(q + rng.normal(size=10) * 2)); can = nl[((t.mask[nl] >> p) & 1) == 1]; L_ = int(rng.integers(15, 19)); k = min(40 - L_, len(can)); m = rng.permutation(can)[:k]; c = {}
    for x in m: c[t.names[x]] = c.get(t.names[x], 0) + 1
    nb = [x for x in pool if t.land[x] and not t.isb[x] and (lambda c, m: c & m == c or c & m == m)(int(t.lcol[x]), 1 << al[p][0] | 1 << al[p][1]) and rng.random() < .5][:4]
    for x in nb: c[t.names[x]] = c.get(t.names[x], 0) + 1
    n = 40 - k - len(nb); pip = t.u[m, 4:9].sum(0)[list(al[p])] + .5; a = int(np.clip(round(n * pip[0] / pip.sum()), 1, n - 1)); c[B[al[p][0]]] = c.get(B[al[p][0]], 0) + a; c[B[al[p][1]]] = c.get(B[al[p][1]], 0) + n - a; return c
if __name__ == '__main__':
    n, pods = int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 2000; rng = np.random.default_rng(39200); lib = t.packs(f'{W}{SET}_lib').reshape(-1, 16); b = Rand(rng); p = play(Tables(deal(lib, pods, rng)), [b]); C = [deck(x[x >= 0], rng, int(q)) for x, q in zip(p, b.pair)]
    assert all(sum(c.values()) == 40 for c in C); P_ = write(f'{W}{SET}_t0d', C); json.dump(P_, open(f'{W}{SET}_t0.json', 'w')); json.dump(C, open(f'{W}{SET}_t0_cards.json', 'w')); np.savez(f'{W}{SET}_t0.npz', a=rng.integers(0, len(C), n), b=rng.integers(0, len(C), n), s=rng.integers(1, 2 ** 60, n)); X = fitj.counts(t, C); print('decks', len(C), 'lands', (X @ t.land).mean(), 'cards never in a deck', [t.names[i] for i in range(t.nb) if X[:, i].sum() == 0], 'fewest', np.sort(X[:, :t.nb].sum(0))[:5], C[0])
