"""final.py make K | read : 391's last test. own = every seat the same bot; alone = one seat of eight, seven of 390's bot in the others"""
from rounds import *
import csv, gzip
def human(n, skip):
    sys.path.insert(0, '/home/user/private-repo/organic'); import deck_lists as D_; R = [r for r in csv.DictReader(gzip.open(f'/home/user/private-repo/organic/pools/bo1-dec27/{SET}.tsv.gz', 'rt'), delimiter='\t') if r['split'] != 'train' and (SET != 'fdn' or r['old_eval'] == '0') and r['build'] == '0']
    r5 = np.random.default_rng(5); R = [R[i] for i in r5.permutation(len(R))][skip:skip + n]; o = f'{W}{SET}_hum{skip}'; os.makedirs(o, exist_ok=True); P_ = []
    for r in R: p = f'{o}/{r["deck"]}.json'; D_.write_deck(Path(p), r['deck'], D_.parse(r['cards'])); P_.append(p)
    return P_
def arms(k, seed, pods):
    """name -> decks; every arm drafts the same packs"""
    if SET != 'fdn':
        for q, (n_, s_) in enumerate(((pods, seed), (pods * 8, seed + 1000000))): os.system(f'python3 packs.py {SET.upper()} {n_} {s_} {W}{SET}_f{q + 1}')
    else: os.system(f'cd /home/user/gorge && /tmp/packdump -set {SET.upper()} -pods {pods} -seed {seed} -out {W}{SET}_f1 && /tmp/packdump -set {SET.upper()} -pods {pods * 8} -seed {seed + 1000000} -out {W}{SET}_f2')
    own, al = t.packs(f'{W}{SET}_f1'), t.packs(f'{W}{SET}_f2'); base, jb = first_bot(k); j = load(k); a = drafter(j, fill); n = loadnet(k); S = len(al) * 8; one = np.arange(S) % 8 == np.repeat(np.arange(len(al)) % 8, 8)
    o, x = run(base, own), run(a, own, n); b1, x1 = run(base, al)[one], run(a, al, n, seats=one, base=base)[one]
    return {'own: 390': decks_of(jb, o, False), 'own: new': decks_of(j, x), 'own: 390 picks, new builder': decks_of(j, o), 'alone: 390': decks_of(jb, b1, False), 'alone: new': decks_of(j, x1)}
def make(tag, k, seed, pods, hum, g):
    A = arms(k, seed, pods); rng = np.random.default_rng(seed); n = pods * 8; opp, sd = rng.integers(0, len(hum), (n, g)), rng.integers(1, 2 ** 60, (n, g)); P_ = list(hum); rows = []
    for q, (nm, D_) in enumerate(A.items()):
        for i, p in enumerate(write(f'{W}{SET}_{tag}_{q}', D_)): P_.append(p); rows += [(len(P_) - 1, opp[i, h], sd[i, h], q, i) for h in range(g)]
    R = np.array(rows); R = R[rng.permutation(len(R))]; json.dump(P_, open(f'{W}{SET}_{tag}.json', 'w')); np.savez(f'{W}{SET}_{tag}.npz', a=R[:, 0], b=R[:, 1], s=R[:, 2], arm=R[:, 3], deck=R[:, 4], names=list(A)); print('games', len(R))
def read(tag):
    z = np.load(f'{W}{SET}_{tag}.npz'); w = fitj.outs(f'{W}out/{SET}_{tag}.*.npz', len(z['a'])); print('refused', int(np.isnan(w).sum())); M = {nm: np.array([np.nanmean(w[(z['arm'] == q) & (z['deck'] == i)]) for i in range(z['deck'].max() + 1)]) for q, nm in enumerate(z['names'])}
    def e(d, own): c = d.reshape(-1, 8).mean(1) if own else d; return f'{100 * c.mean():.1f} +-{196 * c.std(ddof=1) / len(c) ** .5:.1f}'
    for nm, d in M.items(): kind = nm.split(':')[0]; own = kind == 'own'; b = M.get(kind + ': 390'); print(f'{nm:30s} {e(d, own)}   v 390: {e(d - b, own)}', flush=True)
if __name__ == '__main__':
    if sys.argv[1] == 'dev': make(f'dv{sys.argv[2]}', int(sys.argv[2]), 782000 + 100000 * int(sys.argv[2]), 60, human(1200 if SET == 'fdn' else 700, 300 if SET == 'fdn' else 0), 16)
    if sys.argv[1] == 'make': make('fin', int(sys.argv[2]), 783000, 150, human(3000, 4500 if SET == 'fdn' else 700), 16)
    if sys.argv[1] == 'read': read(sys.argv[2])
