"""mix.py: is our picker stuck near where it started? Picks by our score + b x DraftFM's (people's picks) score, same packs as compare.py, judged by c1's judge and people's judge (decks built by c1's judge)"""
from blend import *
class Mix:
    def __init__(s, a, b, w): s.a, s.b, s.w = a, b, w
    def start(s, d): s.a.start(d); s.b.start(d)
    def scores(s, d): x, y = s.a.scores(d), s.b.scores(d); return np.where(d.pack >= 0, x + s.w * np.maximum(y, -1e6), -1e9)
if __name__ == '__main__':
    H = humans.load(); rng = np.random.default_rng(39100); ix = {x: i for i, x in enumerate(H['ids'])}; st = [r for r in lists(lambda r: r['old_eval'] == '1') if r['draft'] in ix]; i = np.array([ix[st[k]['draft']] for k in rng.permutation(len(st))[:1200]]); P_, K_ = H['packs'][i], H['picks'][i]; j = load(3); q = np.load(W + 'people_half.npz'); pa, pb = (q['av'], q['aw'], None, None), (q['bv'], q['bw'], None, None); pj = Judge(t, np.pad(pa[0], (0, 5)), pa[1]); J = (j.v[:t.nb], j.w, j.e, j.kw); base = fitj.score_X(t, fitj.counts(t, json.load(open(W + 'cmp_decks.json'))['packs: person']), pb); fm = DraftFM(t)
    pk = t.packs(f'{W}fdn_f1')
    for x in (0, .25):
        jb = blend(x, j, pa); net = loadnet(3) if x == 0 else None; o = Ours(drafter(jb, fill), net); u = 1. if net is not None else .05
        for w in (0, .15, .3, .6, 1, 2):
            for nm, mk in (('packs', lambda: Replay(P_, K_, True)), ('own table', lambda: Tables(pk))):
                p = play(mk(), [Mix(o, fm, w * u)]); D = decks_of(jb, p); X = fitj.counts(t, D); print(f'judge blend {x} DraftFM weight {w:4} {nm:10s} c1 judge {fitj.score_X(t, X, J).mean():.3f}  people judge v person {fitj.score_X(t, X, pb).mean() - base.mean():+.3f}  gold {(X @ ((t.u[:, 4:9] > 0).sum(1) > 1)).mean():.2f}', flush=True)
