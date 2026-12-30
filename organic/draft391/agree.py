"""agree.py N: on held-out people's drafts, how often each bot's first choice is the card the person took (same pack, the person's picks so far)"""
from bots import *; import humans
if __name__ == '__main__':
    H = humans.load(); N = int(sys.argv[1]); r = np.random.default_rng(1); top = (H['wr'] >= .62) & (H['g'] >= 100); ho = H['split'] == 2
    for nm, u in (('all held-out', ho), ('held-out, 60%+ players', H['split'] == 3)):
        i = np.nonzero(u)[0]; i = r.permutation(i)[:N]; P_, K_ = H['packs'][i], H['picks'][i]; T0 = time.time(); m = Mtgda(t); x = m.whole(P_, K_); S = {'mtgda': x.argmax(2)}
        for q, b in (('new', new_bot()[0]), ('390', old_bot()[0]), ('draftfm', DraftFM(t))):
            d = Replay(P_, K_, False); b.start(d); s = []
            while d.k < 42: s.append(b.scores(d).argmax(1)); d.take(s[-1])
            S[q] = np.stack(s, 1)
        multi = np.tile(np.arange(14) < 13, 3); got = {q: np.take_along_axis(P_, s[:, :, None], 2)[:, :, 0] for q, s in S.items()}
        print(nm, len(i), {q: (round(float((g == K_).mean()), 4), 'first picks', round(float((g == K_)[:, 0].mean()), 3)) for q, g in got.items()}, 'new=mtgda', (got['new'] == got['mtgda']).mean().round(3), flush=True)
