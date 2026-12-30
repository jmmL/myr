"""export.py K OUT: network K and its judge as one file for the engine's drafter and builder (judge:OUT)"""
from rounds import *
def export(k, out):
    j = load(k); a = drafter(j, fill); n = loadnet(k); r = lambda x: [[float(f'{v:.7g}') for v in q] for q in x.detach().double().tolist()]; l = lambda m: dict(w=r(m.weight), b=[float(f'{v:.7g}') for v in m.bias.detach().double().tolist()])
    C = {}
    for i, c in enumerate(t.names[:t.nb]):
        q = dict(v=float(j.v[i]), u=t.u[i].tolist(), e=j.e[i].tolist()); h = [sum(1 << z for z in y) for y in t.F[c].get('hyb', [])]
        if h: q['hybrid'] = h
        if t.lcol[i]: q['gives'] = int(t.lcol[i])
        C[c] = q
    json.dump(dict(cards=C, shape=a.w.tolist(), filler=a.fill.tolist(), par=a.par, beta=a.beta, open=a.open, shape_weight=a.sw, pair=j.kw.tolist(), lands=True, net=dict(tau=float(n.tau), card=[l(n.c[0]), l(n.c[2])], out=[l(n.p[0]), l(n.p[2])])), open(out, 'w'))
if __name__ == '__main__':
    k, out = int(sys.argv[1]), sys.argv[2]; export(k, out)
    if len(sys.argv) > 3:  # parity with the engine: same packs, same network
        os.system(f'cd /home/user/gorge && go build -o /tmp/draftres_net ./cmd/draftres && rm -rf /tmp/dpar && /tmp/draftres_net -set {SET.upper()} -seats 8 -pods 100 -seed 1000 -out /tmp/dpar -variants judge:{out} -builders judge:{out} -dplay none'); R = [json.loads(q) for q in open('/tmp/dpar/chunk-0000/decks.jsonl')]; j = load(k); p = run(drafter(j, fill), t.packs(W + 'p1000'), loadnet(k)); G = np.array([[t.ix[x] for x in q['pool']] for q in R]); T = G.shape[1]
        print('picks the same', (G == p[:, :T]).mean(), 'tables wholly the same', (G == p[:, :T]).reshape(100, -1).all(1).mean()); D_ = decks_of(j, G.astype(np.int16)); ok = 0
        for r_, d in zip(R, D_):
            c = {}
            for x in r_['cards']: c[x['name']] = c.get(x['name'], 0) + x['count']
            ok += c == d
        print('decks the same from the same pools', ok / 800)
