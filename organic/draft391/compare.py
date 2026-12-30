"""compare.py make | read : Foundations, our bot against people, a public neural bot and rules-based bots.
Same packs: 1,200 held-out drafts of strong players (60%+ win rate); every arm picks from the packs that player saw. Tables: 150 tables of eight on engine packs.
All decks meet the same opponents (held-out decks of people of every level) with the same shuffles; c1 without search plays both sides."""
from bots import *; import humans, csv, gzip, shutil
sys.path.insert(0, '/home/user/private-repo/organic'); import deck_lists as D_
def lists(split_ok):
    return [r for r in csv.DictReader(gzip.open(f'/home/user/private-repo/organic/pools/bo1-dec27/{SET}.tsv.gz', 'rt'), delimiter='\t') if r['split'] != 'train' and r['build'] == '0' and split_ok(r)]
def go(variants, builders, pods, seed, tag):
    o = f'/tmp/w/go_{tag}'; shutil.rmtree(o, ignore_errors=True); os.system(f'cd /home/user/gorge && /tmp/draftres_net -set FDN -pods {pods} -seed {seed} -dplay none -builders {builders} -variants "{variants}" -out {o} 2>/dev/null'); R = [json.loads(l) for l in open(o + '/chunk-0000/decks.jsonl')]; D = []
    for r in R:
        c = {}
        for x in r['cards']: c[x['name']] = c.get(x['name'], 0) + x['count']
        D.append(c)
    return R, D
NEW = 'judge:/home/user/private-repo/organic/draft391/fdn-net3.json'; TUNED = 'knob:cfm=8;bias=G3/B-2/R-2;sig=2+r=/tmp/w/champ.json#dv'
def make():
    rng = np.random.default_rng(39100); H = humans.load(); ix = {x: i for i, x in enumerate(H['ids'])}; st = [r for r in lists(lambda r: r['old_eval'] == '1') if r['draft'] in ix]; st = [st[i] for i in rng.permutation(len(st))]; use, rest = st[:1200], st[1200:]; ot = lists(lambda r: r['old_eval'] == '0'); ot = [ot[i] for i in rng.permutation(len(ot))]; opp = rest + ot[:round(len(rest) * .813 / .187)]; print('strong drafts', len(st), 'opponents', len(opp), 'strong among them', len(rest))
    i = np.array([ix[r['draft']] for r in use]); P_, K_ = H['packs'][i], H['picks'][i]; pad = np.full((len(i), 48), -1, np.int16); pad[:, :42] = K_; nb, j = new_bot(); ob, jo = old_bot(); m = Mtgda(t); A = {}
    A['packs: person'] = [D_.parse(r['cards']) for r in use]; A['packs: person, our builder'] = decks_of(j, pad)
    A['packs: new'] = decks_of(j, play(Replay(P_, K_, True), [nb])); A['packs: 390'] = decks_of(jo, play(Replay(P_, K_, True), [ob]), False); A['packs: mtgda, our builder'] = decks_of(j, play(Replay(P_, K_, True), [m])); print('packs done', flush=True)
    pk = t.packs(f'{W}fdn_f1'); S = 1200; half = (np.arange(S) + np.repeat(np.arange(150), 8)) % 2; A['own: new'] = decks_of(j, play(Tables(pk), [nb])); A['own: mtgda'] = decks_of(j, play(Tables(pk), [m])); hd = decks_of(j, play(Tables(pk), [nb, m], half)); A['4v4: new | mtgda'] = hd; print('tables done', flush=True)
    for nm, v, b in (('own: ratings bot', 'committed', 'best23'), ('own: tuned bot', TUNED, 'best23')): A[nm] = go(v, b, 150, 783000, 'x')[1]
    R, D = go(f'{NEW},committed', f'{NEW},best23', 150, 783000, 'x'); print(R[0].keys(), len(R)); lab = [(r.get('variant'), r['builder']) for r in R]; print(set(lab)); keep = [q for q, (v, b) in enumerate(lab) if v.startswith('judge') == b.startswith('judge')]; assert len(keep) == S; A['4v4: new | ratings bot'] = [D[q] for q in keep]; kind = np.array([0 if lab[q][0].startswith('judge') else 1 for q in keep])
    os.makedirs(W + 'cmp_opp', exist_ok=True); F = write(W + 'cmp_opp', [D_.parse(r['cards']) for r in opp]); g = 16; op, sd = rng.integers(0, len(F), (S, g)), rng.integers(1, 2 ** 60, (S, g)); rows = []
    for q, (nm, Dk) in enumerate(A.items()):
        assert len(Dk) == S; n0 = len(F); F += write(f'{W}cmp_{q}', Dk); gg = g if nm.startswith('packs') else 12; rows += [(n0 + d, op[d, h], sd[d, h], q, d) for d in range(S) for h in range(gg)]
    R_ = np.array(rows); R_ = R_[rng.permutation(len(R_))]; json.dump(F, open(W + 'cmp.json', 'w')); np.savez(W + 'cmp.npz', a=R_[:, 0], b=R_[:, 1], s=R_[:, 2], arm=R_[:, 3], deck=R_[:, 4], names=list(A), h1=half, h2=kind, wr=np.array([float(r['wr']) for r in use])); print('games', len(R_)); json.dump({k: v for k, v in A.items()}, open(W + 'cmp_decks.json', 'w'))
def read(tag='cmp'):
    z = np.load(f'{W}{tag}.npz'); w = fitj.outs(f'{W}out/{tag}.*.npz', len(z['a'])); print('refused', int(np.isnan(w).sum())); M = {str(nm): np.array([np.nanmean(w[(z['arm'] == q) & (z['deck'] == i)]) for i in range(1200)]) for q, nm in enumerate(z['names'])}
    c = lambda d: f'{100 * d.mean():5.1f} +-{196 * d.std(ddof=1) / len(d) ** .5:.1f}'; pod = lambda d: d.reshape(-1, 8).mean(1)
    for nm, d in M.items():
        if nm.startswith('packs'): print(f'{nm:32s}', c(d), '  v the person', c(d - M['packs: person']), '  v new', c(d - M['packs: new']))
        elif nm.startswith('own'): print(f'{nm:32s}', c(pod(d)), '  v new', c(pod(d) - pod(M['own: new'])))
        else: h = z['h1'] if 'mtgda' in nm else z['h2']; X = d.reshape(-1, 8); hh = h.reshape(-1, 8); a = np.array([x[k == 0].mean() for x, k in zip(X, hh)]); b = np.array([x[k == 1].mean() for x, k in zip(X, hh)]); print(f'{nm:32s}', 'new', c(a), 'other', c(b), 'gap', c(a - b))
if __name__ == '__main__': make() if sys.argv[1] == 'make' else read(*sys.argv[2:])
