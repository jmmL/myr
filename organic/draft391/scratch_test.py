"""scratch_test.py make | read (DSET=mh3): the bot from scratch (judge 4, net 4) on the packs 1,200 strong players saw, against people's full lists.
Arms: the person; the person's picks and DraftFM's picks with the from-scratch builder; the bot of the first MH3 run, which started from people's decks (/tmp/w/old25); random picks; ours after each round"""
from both import *; from gen_scratch import Rand
def old():
    z = np.load(f'{W}old25/{SET}_j3.npz'); j = Judge(t, z['v'], z['w'], z['e'], z['kw']); n = Net(); n.load_state_dict(torch.load(f'{W}old25/{SET}_net3.pt')); X = fitj.counts(t, json.load(open(f'{W}old25/{SET}_t0_cards.json'))[:4000]).sum(0) * (t.land == 0); return Ours(drafter(j, X @ t.u / X.sum()), n), j  # its own average card
if __name__ == '__main__':
    if sys.argv[1] == 'make':
        use, rest, P_, K_ = same_packs(); rng = np.random.default_rng(39301); j = load(4); R = lambda: Replay(P_, K_, True); pad = np.full((1200, 48), -1, np.int16); pad[:, :42] = K_; ob, jo = old(); A = {'person': [D_.parse(r['cards']) for r in use], 'person, scratch builder': decks_of(j, pad), 'draftfm, scratch builder': decks_of(j, play(R(), [DraftFM(t)])), 'started from people': decks_of(jo, play(R(), [ob])), 'random picks, scratch builder': decks_of(j, play(R(), [Rand(rng)]))}
        for k in (1, 2, 4): b, jk = new_bot(k); A[f'scratch {k}'] = decks_of(jk, play(R(), [b]))
        G = write(F_ + 'st_opp', [D_.parse(r['cards']) for r in rest]); op, sd = rng.integers(0, len(G), (1200, 16)), rng.integers(1, 2 ** 60, (1200, 16)); T_ = []
        for q, (k, D) in enumerate(A.items()): n0 = len(G); G += write(f'{F_}st_{q}', D); g = 6 if k in ('random picks, scratch builder', 'scratch 1', 'scratch 2') else 16; T_ += [(n0 + d, op[d, h], sd[d, h], q, d) for d in range(1200) for h in range(g)]
        T_ = np.array(T_); T_ = T_[rng.permutation(len(T_))]; json.dump(G, open(F_ + 'st.json', 'w')); np.savez(F_ + 'st.npz', a=T_[:, 0], b=T_[:, 1], s=T_[:, 2], arm=T_[:, 3], deck=T_[:, 4], names=list(A)); json.dump(A, open(F_ + 'st_decks.json', 'w')); print('games', len(T_))
    else:
        if not os.path.exists(F_ + 'people_half.npz'): halves()
        z = np.load(F_ + 'st.npz'); w = fitj.outs(f'{W}out/{SET}_st.*.npz', len(z['a'])); A = json.load(open(F_ + 'st_decks.json')); q = np.load(F_ + 'people_half.npz'); pj = lambda D: fitj.score_X(t, fitj.counts(t, D), (q['bv'], q['bw'], None, None)); f = lambda d: f'{100 * d.mean():5.1f} +-{196 * d.std(ddof=1) / len(d) ** .5:.1f}'; M = {k: np.array([np.nanmean(w[(z['arm'] == i) & (z['deck'] == d)]) for d in range(1200)]) for i, k in enumerate(A)}; print('refused', np.isnan(w).sum()); p0 = pj(A['person'])
        for k, d in M.items(): e = pj(A[k]) - p0; print(f'{k:32s} {f(d)}  v person {f(d - M["person"])}  v from people {f(d - M["started from people"])}   people judge (points) {25 * e.mean():+.1f} +-{49 * e.std() / 1200 ** .5:.1f}')
