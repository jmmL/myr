"""391: card table, judge, builder, drafting tables. Seats are rows (pod*8+seat); a card is its number in Table.names; -1 = none"""
import ctypes as ct, json, numpy as np, os, re
from pathlib import Path
L = ct.CDLL(os.environ.get('SIM', '/tmp/w/sim.so'))
B = ('Plains', 'Island', 'Swamp', 'Mountain', 'Forest'); TH = int(os.environ.get('TH', 4))
P = lambda a: a.ctypes.data_as(ct.c_void_p)
D = ct.c_double
class Table:
    """names: every card of the set's packs, basics last. facts from facts.py"""
    def __init__(t, facts):
        F = json.load(open(facts)); t.F = F; t.names = sorted(k for k in F if k not in B) + list(B); t.ix = {k: i for i, k in enumerate(t.names)}; t.n = len(t.names); t.nb = t.n - 5
        def u(f):
            mv = f['mv']; return [0, 1] + [0] * 13 if f['land'] else [1, 0, float(f['cre']), mv] + f['pips'] + [float(x) for x in (mv <= 1, mv == 2, mv == 3, mv == 4, mv == 5, mv >= 6)]
        t.u = np.array([u(F[k]) for k in t.names], float); t.land = (t.u[:, 1] > 0).astype(np.int32)
        need = [sum((p > 0) << i for i, p in enumerate(F[k]['pips'])) for k in t.names]; hyb = [[sum(1 << i for i in h) for h in F[k].get('hyb', [])] for k in t.names]
        t.mask = np.array([sum((not (m & ~al) and all(h & al for h in hy)) << q for q, al in enumerate(1 << a | 1 << b for a in range(5) for b in range(a + 1, 5))) for m, hy in zip(need, hyb)], np.int32)
        t.lcol = np.array([F[k].get('lcol', 0) for k in t.names], np.int32); t.isb = np.array([k in B for k in t.names])
    def packs(t, prefix):
        nm = Path(prefix + '.names').read_text().split('\n')[:-1]; a = np.fromfile(prefix + '.u16', '<u2').reshape(-1, 8, 3, 16).astype(np.int32); m = np.array([t.ix[x] for x in nm] , np.int32)
        return np.where(a == 65535, -1, m[np.minimum(a, len(m) - 1)]).astype(np.int16)
class Judge:
    """v per card (basics 0), w 22 shape weights, optional pair terms e (n,K) with signs kw; own-square already taken out of v"""
    def __init__(j, t, v, w, e=None, kw=None):
        j.t = t; j.v = np.zeros(t.n); j.v[:t.nb] = v[:t.nb]; j.w = np.array(w, float); j.e = np.zeros((t.n, 0)) if e is None else np.array(e, float, order='C'); j.kw = np.zeros(0) if kw is None else np.array(kw, float)
    def build(j, pool, lands=True):
        t = j.t; pool = np.ascontiguousarray(pool, np.int16); S, n = pool.shape; sc = np.zeros(S); on = np.zeros((S, n), np.uint8); bas = np.zeros((S, 5), np.int32)
        L.build_many(S, n, P(pool), t.n, j.e.shape[1], P(t.u), P(j.v), P(j.w), P(j.e), P(j.kw), P(t.mask), P(t.land), P(t.lcol), int(lands), P(sc), P(on), P(bas), TH); return sc, on, bas
class StageA:
    def __init__(a, t, path):
        q = json.load(open(path)); a.t = t; a.v = np.array([q['cards'][k]['v'] if k in q['cards'] else 0. for k in t.names]); a.w = np.array(q['shape'], float); a.fill = np.array(q['filler'], float); a.par, a.beta, a.open, a.sw = q['par'], q['beta'], q['open'], q['shape_weight']
        a.known = np.array([k in q['cards'] for k in t.names]); a.col = t.u[:, 4:9] > 0
    def scores(a, picks, pack, ops):
        t = a.t; picks = np.ascontiguousarray(picks, np.int16); pack = np.ascontiguousarray(pack, np.int16); out = np.zeros(pack.shape); ops = np.ascontiguousarray(ops)
        L.stage_a(len(pack), picks.shape[1], pack.shape[1], P(picks), P(pack), P(ops), t.n, P(t.u), P(a.v), P(a.w), P(t.mask), P(t.land), P(a.fill), D(a.par), D(a.beta), D(a.open), D(a.sw), P(out), TH)
        return np.where((pack >= 0) & ~a.known[np.maximum(pack, 0)], -1., out)
    def best(a, pack):
        """per seat and colour, the best value above par in the pack"""
        x = np.where(pack >= 0, a.v[np.maximum(pack, 0)] - a.par, 0.); return np.maximum(0, (x[..., None] * a.col[np.maximum(pack, 0)] * (pack >= 0)[..., None])).max(1)
class Drafts:
    """packs [P,8,3,16] -> steps. Each step: .pack [S,16], .picks [S,48], then .take(slot)"""
    def __init__(d, packs):
        d.all = packs; d.P = len(packs); d.S = d.P * 8; d.size = int((packs[0, 0, 0] >= 0).sum()); d.picks = np.full((d.S, 48), -1, np.int16); d.k = 0; d.T = 3 * d.size; d._open()
    def _open(d): d.cur = d.all[:, :, d.k // d.size].copy()
    @property
    def pack(d): return d.cur.reshape(d.S, 16)
    @property
    def pin(d): return d.k % d.size
    def take(d, slot):
        r = np.arange(d.S); c = d.cur.reshape(d.S, 16); d.picks[r, d.k] = c[r, slot]; assert (d.picks[:, d.k] >= 0).all(); c[r, slot] = -1; rd = d.k // d.size; d.k += 1
        if d.k < d.T:
            if d.pin == 0: d._open()
            else: d.cur = np.roll(d.cur, -1 if rd == 1 else 1, 1)
def names_deck(t, pool, on, bas):
    c = {}
    for x, o in zip(pool, on):
        if o: c[t.names[x]] = c.get(t.names[x], 0) + 1
    for i in range(5):
        if bas[i]: c[B[i]] = c.get(B[i], 0) + int(bas[i])
    return c
def draft_a(t, a, packs):
    d = Drafts(packs); ops = np.zeros((d.S, 6))
    while d.k < d.T:
        pk = d.pack.copy(); d_pin = d.pin; s = a.scores(d.picks, pk, ops)
        if d_pin >= 2 and d.size - d_pin >= 3: ops[:, :5] += a.best(pk); ops[:, 5] += 1
        d.take(s.argmax(1))
    return d.picks
