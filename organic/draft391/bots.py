"""bots.py: every pick bot behind one call, for recorded packs and for tables. A bot has start(S) and pick(d, rows) -> slot for those seats;
d has S, k, size, pin, picks [S,48], pack [S,16], seen [S,T,16]. rows = seats it plays (it still sees every pack)."""
from rounds import *; import onnxruntime as ort
class Ours:
    """new = our network; net=None = 390's drafter"""
    def __init__(s, a, net=None): s.a, s.net = a, net
    def start(s, d): s.op = np.zeros((d.S, 6))
    def scores(s, d):
        if s.net is None: x = s.a.scores(d.picks, d.pack, s.op)
        else:
            G, C = inputs(s.a, d, s.op)
            with torch.no_grad(): x = s.net(torch.from_numpy(G), torch.from_numpy(C)).numpy()
        if d.pin >= 2 and d.size - d.pin >= 3: s.op[:, :5] += s.a.best(d.pack); s.op[:, 5] += 1
        return np.where(d.pack >= 0, x, -1e9)
class Mtgda:
    def __init__(s, t):
        o = ort.SessionOptions(); o.intra_op_num_threads = TH; s.m = ort.InferenceSession('/tmp/bots/mtgda/draft_model.onnx', o, providers=['CPUExecutionProvider']); s.tab = np.concatenate([np.zeros((1, 543)), np.load(f'/tmp/bots/mtgda_{SET}.npy')]).astype(np.float32); s.n = [i.name for i in s.m.get_inputs()]
    def start(s, d): pass
    def whole(s, seen, picks, bs=256):
        """all steps at once: seen [N,T,16], picks [N,T] (-1 = not yet)"""
        out = []
        for i in range(0, len(seen), bs):
            q = seen[i:i + bs]; pg = np.zeros((len(q), 45, 15), np.int64); pg[:, :q.shape[1]] = q[:, :, :15] + 1; pk = np.zeros((len(q), 45), np.int64); pk[:, :q.shape[1]] = picks[i:i + bs, :q.shape[1]] + 1; out.append(s.m.run(['scores'], dict(card_table=s.tab, pack_gid=pg, pick_gid=pk))[0][:, :q.shape[1]])
        x = np.concatenate(out); return np.where(seen >= 0, np.pad(x, ((0, 0), (0, 0), (0, 1)), constant_values=-1e9), -1e9)
    def scores(s, d):
        # packs with empty slots in the middle are closed up first
        seen = d.seen[:, :d.k + 1]; o = np.argsort(seen < 0, axis=2, kind='stable'); x = s.whole(np.take_along_axis(seen, o, 2), d.picks[:, :d.k + 1])[:, d.k]; y = np.full(x.shape, -1e9); np.put_along_axis(y, o[:, d.k], x, 1); return y
class DraftFM:
    """DraftFM (public, github brianward92/mtga 50b1a953, model v20260809_final_d256, trained on 17Lands picks of all sets, FDN and MH3 included), asked for a strong player's pick (its serving default)"""
    def __init__(s, t, R='/home/user/brianward92/mtga/electron/resources/draftfm/'):
        o = ort.SessionOptions(); o.intra_op_num_threads = TH; V = R + 'model/v20260809_final_d256/'; m = json.load(open(V + 'meta.json')); z = np.load(f'{R}sets/{SET.upper()}/assets.npz'); assert str(z['manifest_hash']) == m['manifest_hash']
        e = ort.InferenceSession(V + 'card_encoder.onnx', providers=['CPUExecutionProvider']).run(['card_emb'], dict(features=z['features'].astype(np.float32)))[0]; nm = {str(x).split(' // ')[0]: i for i, x in enumerate(z['names'])}; s.missing = [k for k in t.names if k.split(' // ')[0] not in nm]; s.tab = np.stack([e[nm.get(k.split(' // ')[0], 0)] for k in t.names]); s.null = np.load(V + 'constants.npz')['pool_null_input'].astype(np.float32)
        s.m = ort.InferenceSession(V + 'scorer.onnx', o, providers=['CPUExecutionProvider']); s.sv = m['serving']; s.pp = int(z['picks_per_pack']); s.sc = [len(z['names']) / 400., float(s.pp == 13), float(s.pp == 14), float(s.pp == 15)]
    def start(s, d): pass
    def scores(s, d):
        S, k = d.S, d.k; pk = d.pack; dup = np.array([[c in r[:i] for i, c in enumerate(r)] for r in pk.tolist()]); off = (pk < 0) | dup; q = np.sort(d.picks[:, :max(k, 1)], 1); new = np.ones(q.shape, bool); new[:, 1:] = q[:, 1:] != q[:, :-1]; n = np.zeros(q.shape, np.int64)
        for i in range(q.shape[1]): n[:, i] = (q == q[:, i:i + 1]).sum(1)
        pool, cnt, pm = (s.tab[q], np.minimum(n, 8), ~new) if k else (np.broadcast_to(s.null, (S, 1, len(s.null))), np.zeros((S, 1), np.int64), np.zeros((S, 1), bool)); r, p = divmod(k, d.size); pos = np.array([r == 0, r == 1, r == 2, p / d.size, max(d.size - 1 - p, 0) / d.size, k / 45, min(k / (3 * d.size), 1)], np.float32); f = lambda v: np.full(S, v, np.int64)
        x = s.m.run(['logits'], dict(pool_emb=pool.astype(np.float32), pool_counts=cnt, pool_mask=pm, pack_emb=s.tab[np.maximum(pk, 0)].astype(np.float32), pack_mask=off, wr_id=f(s.sv['wr_id']), games_id=f(s.sv['games_id']), format_id=f(0), position=np.tile(pos, (S, 1)), set_scalars=np.tile(np.array(s.sc, np.float32), (S, 1))))[0]; return np.where(off, -1e9, x)
class Replay:
    """a person's recorded packs; other=True: the bot takes its own picks and a card it already took is gone when the pack comes back"""
    def __init__(d, packs, picks, own):
        d.all = packs; d.S = len(packs); d.T = 42; d.size = 14; d.hp = picks; d.own = own; d.k = 0; d.picks = np.full((d.S, 48), -1, np.int16); d.seen = np.full((d.S, 42, 16), -1, np.int16); d._see()
    pin = property(lambda d: d.k % d.size); pack = property(lambda d: d.seen[:, d.k])
    def _see(d):
        p = d.all[:, d.k].copy()
        if d.own and d.pin >= 8:
            j = d.k - 8; mine = d.picks[:, j]; m = p == mine[:, None]; theirs = d.hp[:, j]; u = m.any(1) & (mine != theirs)  # the same card may be there twice: count copies
            left = (d.all[:, j] == mine[:, None]).sum(1) - 1; now = m.sum(1); u &= now > left; r = np.nonzero(u)[0]; p[r, m[r].argmax(1)] = -1; r = np.nonzero((p >= 0).sum(1) == 0)[0]; p[r, 0] = theirs[r]  # nothing left: the card the person took
        d.seen[:, d.k] = p
    def take(d, slot):
        r = np.arange(d.S); d.picks[r, d.k] = d.pack[r, slot] if d.own else d.hp[:, d.k]; assert (d.picks[:, d.k] >= 0).all(); d.k += 1
        if d.k < d.T: d._see()
class Tables(Drafts):
    def __init__(d, packs): d.seen = np.full((packs.shape[0] * 8, 48, 16), -1, np.int16); super().__init__(packs); d.seen[:, 0] = d.pack
    def take(d, slot):
        super().take(slot)
        if d.k < d.T: d.seen[:, d.k] = d.pack
def play(d, bots, who=None):
    """bots: list; who: per seat which bot (default 0)"""
    for b in bots: b.start(d)
    who = np.zeros(d.S, int) if who is None else who; r = np.arange(d.S)
    while d.k < d.T: x = np.stack([b.scores(d) for b in bots]); d.take(x[who, r].argmax(1))
    return d.picks
def new_bot(k=3): j = load(k); return Ours(drafter(j, fill), loadnet(k)), j
def old_bot(k=3): b, j = first_bot(k); return Ours(b), j
