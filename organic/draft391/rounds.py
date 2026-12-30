"""391 rounds. rounds.py fit K | learn K SECS [share] | draft K PODS GAMES | (play.sh rK) ... data: t0 (first 160,000 games) and r1..rK"""
from net2 import *; import fitj, subprocess
W = '/tmp/w/'; SET = os.environ.get('DSET', 'fdn'); t = Table(f'{W}{SET}_facts.json')
def dataset(k):
    X, A, BB, Y, o = [], [], [], [], 0
    for g in ['t0'] + [f'r{i}' for i in range(1, k)]:
        c = fitj.counts(t, json.load(open(f'{W}{SET}_{g}_cards.json'))); z = np.load(f'{W}{SET}_{g}.npz'); y = fitj.outs(f'{W}out/{SET}_{g}.*.npz', len(z['a'])); u = np.isfinite(y); X.append(c); A.append(z['a'][u] + o); BB.append(z['b'][u] + o); Y.append(y[u]); o += len(c)
    return map(np.concatenate, (X, A, BB, Y))
def load(k): z = np.load(f'{W}{SET}_j{k}.npz'); return Judge(t, z['v'], z['w'], z['e'] if 'e' in z else None, z['kw'] if 'kw' in z else None)
def drafter(j, fill):
    """390's drafter driven by judge j: it gives the network its inputs"""
    a = object.__new__(StageA); a.t = t; a.v = j.v.copy(); a.w = j.w; a.e, a.kw = j.e, j.kw; a.fill = fill; a.par = float(np.quantile(j.v[t.land == 0], .35)); a.beta, a.open, a.sw = 12., 1., 1.; a.known = ~t.isb; a.col = t.u[:, 4:9] > 0; return a
def filler():
    """facts of an average non-land card of a person's deck (390 kept Foundations' in fill.npy)"""
    if SET == 'fdn': return np.load(W + 'fill.npy').astype(float)
    X = fitj.counts(t, json.load(open(f'{W}{SET}_t0_cards.json'))[:4000]).sum(0) * (t.land == 0); return X @ t.u / X.sum()
fill = filler()
def write(path, decks):
    sys.path.insert(0, '/home/user/private-repo/organic'); import deck_lists as D_; os.makedirs(path, exist_ok=True); P_ = []
    for i, c in enumerate(decks): p = f'{path}/{i}.json'; D_.write_deck(Path(p), f'd{i}', c); P_.append(p)
    return P_
def decks_of(j, picks, lands=True): sc, on, bas = j.build(picks, lands); return [names_deck(t, picks[i], on[i], bas[i]) for i in range(len(picks))]
def first_bot(k):
    """390's bot: on Foundations its own file, on another set the same method fitted on this set's games"""
    if SET == 'fdn': b = StageA(t, W + 'j3.json'); return b, Judge(t, b.v, b.w)
    z = np.load(f'{W}{SET}_b{k}.npz'); j = Judge(t, z['v'], z['w']); return drafter(j, fill), j
def loadnet(k): n = Net(); n.load_state_dict(torch.load(f'{W}{SET}_net{k}.pt')); return n
if __name__ == '__main__':
    c, k = sys.argv[1], int(sys.argv[2]); rng = np.random.default_rng(3910 + k); torch.manual_seed(3910 + k); pr = fitj.ratings(t) if SET == 'fdn' and not os.environ.get('SCRATCH') else None
    if c == 'fit':
        X, a, b, Y = dataset(k); v, w, e, kw = fitj.fit(t, X, a, b, Y, prior=pr, lam=270 / len(Y), K=8, lamp=680 / len(Y), it=250); np.savez(f'{W}{SET}_j{k}.npz', v=v, w=w, e=e, kw=kw); 
        if SET != 'fdn' or os.environ.get('SCRATCH'): v0, w0, _, _ = fitj.fit(t, X, a, b, Y, lam=270 / len(Y)); np.savez(f'{W}{SET}_b{k}.npz', v=v0, w=w0)  # 390's judge on this set: no pair terms
        print('judge', k, 'games', len(Y)); o = np.argsort(-v); print([t.names[i] for i in o[:10]]); print({t.names[i]: round(float(v[i]), 2) for i in range(t.nb) if t.land[i]}); print('shape', w.round(3))
    if c == 'learn':
        j = load(k); a = drafter(j, fill); lib = t.packs(f'{W}{SET}_lib').reshape(-1, 16); dev = t.packs(f'{W}{SET}_dev')[:400]; n = loadnet(k - 1) if k > 1 else Net(); base = first_bot(k)[0]
        ck = checker(a, base, [j], dev); print('before', ck(n), '390 drafter', load(k).build(run(base, dev))[0].mean(), flush=True); improve(a, n, j, lib, rng, float(sys.argv[3]), pods=256, mb=8192, share=float(sys.argv[4]) if len(sys.argv) > 4 else 0., check=ck, every=25); torch.save(n.state_dict(), f'{W}{SET}_net{k}.pt')
    if c == 'draft':
        pods, N = int(sys.argv[3]), int(sys.argv[4]); j = load(k); a = drafter(j, fill); n = loadnet(k); lib = t.packs(f'{W}{SET}_lib').reshape(-1, 16); D_ = []
        p = run(a, deal(lib, pods, rng), n, sample=True); D_ += decks_of(j, p); p = run(a, deal(lib, pods // 2, rng), n); D_ += decks_of(j, p); s = rng.random(pods * 4) < .4; p = run(a, deal(lib, pods // 2, rng), n, seats=s, sample=True, base=first_bot(k)[0]); D_ += decks_of(j, p)
        jn = Judge(t, j.v + rng.normal(size=t.n) * .06 * (~t.isb), j.w, j.e, j.kw); p = run(a, deal(lib, pods // 4, rng), n, sample=True); D_ += decks_of(jn, p)
        H = json.load(open(f'{W}{SET}_t0_cards.json')); hp = json.load(open(f'{W}{SET}_t0.json')); hi = [i for i, x in enumerate(hp) if '/hu' in x][:4000]
        if os.environ.get('SCRATCH'):  # nothing from people: opponents are the bots' decks of all rounds so far
            for g in range(1, k): hp += json.load(open(f'{W}{SET}_r{g}.json'))[:12600]; H += json.load(open(f'{W}{SET}_r{g}_cards.json'))[:12600]
            hi = [int(i) for i in rng.permutation(len(H))[:4000]]
        m = len(D_); P_ = write(f'{W}{SET}_r{k}d', D_) + [hp[i] for i in hi]; C = D_ + [H[i] for i in hi]
        A = rng.integers(0, m, N); B_ = np.where(rng.random(N) < .6, rng.integers(0, m, N), m + rng.integers(0, len(hi), N)); json.dump(P_, open(f'{W}{SET}_r{k}.json', 'w')); json.dump(C, open(f'{W}{SET}_r{k}_cards.json', 'w')); np.savez(f'{W}{SET}_r{k}.npz', a=A, b=B_, s=rng.integers(1, 2 ** 60, N)); print('decks', m, 'games', N)
