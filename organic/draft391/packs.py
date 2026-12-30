"""packs.py SET PODS SEED OUT: opens packs from organic/boosters/odds (for sets the engine has no packs for), in packdump's format"""
import gzip, json, sys, numpy as np
st, pods, seed, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]; rng = np.random.default_rng(seed)
q = json.loads(gzip.open(f'/home/user/private-repo/organic/boosters/odds/{st}.json.gz').read())['boosters']; key = [k for k in q if k.endswith('-play') or k.endswith('-draft')] or list(q); q = q[key[0]]; print('booster', key)
names, ix = [], {}
def no(n): return ix.setdefault(n, len(ix))
sh = {k: (np.array([no(c[0]) for c in s['cards']]), np.array([c[4] for c in s['cards']], float), s['balance_colors']) for k, s in q['sheets'].items()}; print({k: (len(v[0]), v[2]) for k, v in sh.items()})
lw = np.array([l['weight'] for l in q['layouts']], float); lw /= lw.sum(); n = pods * 24; A = np.full((n, 16), 65535, '<u2'); pos = np.zeros(n, int); lay = rng.choice(len(lw), n, p=lw)
for l, L in enumerate(q['layouts']):
    m = np.nonzero(lay == l)[0]
    for s, c in L['sheets'].items():
        cards, w, _ = sh[s]; g = np.log(w)[None] + rng.gumbel(size=(len(m), len(w))); top = np.argpartition(-g, c - 1, 1)[:, :c]
        for i in range(c): A[m, pos[m]] = cards[top[:, i]]; pos[m] += 1
print('pack sizes', np.unique(pos)); A.tofile(out + '.u16'); open(out + '.names', 'w').write('\n'.join(ix) + '\n')
