"""both.py: the bot that drafts for c1 and for people (Foundations: DSET=fdn, MH3: DSET=mh3).
judge X      : people's judge on two halves of the training drafts, blended judge (1-X) c1 + 2X people(half A) -> /tmp/w/SET_jb.npz
learn SECS   : pick network for the blended judge, starting from net 3 -> SET_netb.pt
make | read  : same packs as 1,200 strong players; person, our bot, the blended bot, DraftFM; 16 games a deck, c1 plays; and people's judge of half B"""
from compare import *; from people_judge import rows, fit_people
F_ = f'{W}{SET}_'
def halves():
    H = humans.load(); tr = rows(H, lambda r: r['split'] == 'train'); h = np.random.default_rng(4).random(len(tr[0])) < .5; n = float(tr[1].sum() + tr[2].sum()) / 2; o = []
    for k in (h, ~h): m = fit_people(*[x[k] for x in tr], 300 / n); o += [m[0], m[1]]
    np.savez(F_ + 'people_half.npz', av=o[0], aw=o[1], bv=o[2], bw=o[3], matches=2 * n); print('people matches', 2 * n)
def jb(): z = np.load(F_ + 'jb.npz'); return Judge(t, z['v'], z['w'], z['e'], z['kw'])
def netb(): n = Net(); n.load_state_dict(torch.load(F_ + 'netb.pt')); return n
def same_packs():
    H = humans.load(); ix = {x: i for i, x in enumerate(H['ids'])}; rng = np.random.default_rng(39100); held = [r for r in lists(lambda r: True) if r['draft'] in ix]; held = [held[i] for i in rng.permutation(len(held))]; use, rest = [], []
    for r in held: (use if len(use) < 1200 and r['wr'] and float(r['wr']) >= .6 else rest).append(r)
    ok = lambda r: bool(r['wr']) and float(r['wr']) >= .6; share = .187 if SET == 'fdn' else .229; strong = [r for r in rest if ok(r)][:900]; rest = strong + [r for r in rest if not ok(r)][:round(len(strong) * (1 / share - 1))]; print('strong', len(use), 'opponents', len(rest), 'of them strong', len(strong)); i = np.array([ix[r['draft']] for r in use]); return use, rest, H['packs'][i], H['picks'][i]
if __name__ == '__main__':
    c = sys.argv[1]
    if c == 'judge': halves(); x = float(sys.argv[2]); q = np.load(F_ + 'people_half.npz'); j = load(3); np.savez(F_ + 'jb.npz', v=(1 - x) * j.v + 2 * x * np.pad(q['av'], (0, 5)), w=(1 - x) * j.w + 2 * x * q['aw'], e=j.e, kw=j.kw * (1 - x))
    if c == 'learn':
        j = jb(); a = drafter(j, fill); lib = t.packs(F_ + 'lib').reshape(-1, 16); dev = t.packs(F_ + 'dev')[:400]; rng = np.random.default_rng(39150); torch.manual_seed(39150); n = loadnet(3); ck = checker(a, first_bot(3)[0], [j], dev); print('before', ck(n), flush=True); improve(a, n, j, lib, rng, float(sys.argv[2]), pods=256, mb=8192, check=ck, every=25); torch.save(n.state_dict(), F_ + 'netb.pt')
    if c == 'make':
        use, rest, P_, K_ = same_packs(); rng = np.random.default_rng(39101); j, b = load(3), jb(); R = lambda: Replay(P_, K_, True); pad = np.full((1200, 48), -1, np.int16); pad[:, :42] = K_; A = {'person': [D_.parse(r['cards']) for r in use], 'person, our builder': decks_of(j, pad), 'draftfm, our builder': decks_of(j, play(R(), [DraftFM(t)])), 'new': decks_of(j, play(R(), [new_bot()[0]])), 'both': decks_of(b, play(R(), [Ours(drafter(b, fill), netb())]))}
        if SET != 'fdn': ob, jo = old_bot(); A['390 method'] = decks_of(jo, play(R(), [ob]), False)
        G = write(F_ + 'bo_opp', [D_.parse(r['cards']) for r in rest]); op, sd = rng.integers(0, len(G), (1200, 16)), rng.integers(1, 2 ** 60, (1200, 16)); T_ = []
        for q, (k, D) in enumerate(A.items()): n0 = len(G); G += write(f'{F_}bo_{q}', D); T_ += [(n0 + d, op[d, h], sd[d, h], q, d) for d in range(1200) for h in range(16)]
        T_ = np.array(T_); T_ = T_[rng.permutation(len(T_))]; json.dump(G, open(F_ + 'bo.json', 'w')); np.savez(F_ + 'bo.npz', a=T_[:, 0], b=T_[:, 1], s=T_[:, 2], arm=T_[:, 3], deck=T_[:, 4], names=list(A)); json.dump(A, open(F_ + 'bo_decks.json', 'w')); print('games', len(T_))
    if c == 'read':
        z = np.load(F_ + 'bo.npz'); w = fitj.outs(f'{W}out/{SET}_bo.*.npz', len(z['a'])); A = json.load(open(F_ + 'bo_decks.json')); q = np.load(F_ + 'people_half.npz'); pj = lambda D: fitj.score_X(t, fitj.counts(t, D), (q['bv'], q['bw'], None, None)); f = lambda d: f'{100 * d.mean():5.1f} +-{196 * d.std(ddof=1) / len(d) ** .5:.1f}'; M = {k: np.array([np.nanmean(w[(z['arm'] == i) & (z['deck'] == d)]) for d in range(1200)]) for i, k in enumerate(A)}; print('refused', np.isnan(w).sum()); p0 = pj(A['person'])
        for k, d in M.items(): e = pj(A[k]) - p0; print(f'{k:24s} {f(d)}  v person {f(d - M["person"])}  v new {f(d - M["new"])}   people judge (points) {25 * e.mean():+.1f} +-{49 * e.std() / 1200 ** .5:.1f}')
