"""Self-play rollouts with compact (ragged) storage, and evaluation against fixed opponents on fixed deals."""
from __future__ import annotations

import threading

import numpy as np
import torch

import inputs3
from env import Env, END_NATURAL, OPP_HBOT, OPP_RANDOM
from model import to_tensors
try:  # per-game deck results (organic/deck_results.py); older cloud packs that lack it just skip the log
    import deck_results
except ImportError:
    class deck_results:  # noqa: N801
        record = staticmethod(lambda *a, **k: None)

AK_PLAY_LAND = 1


OPT_RAGGED = ("opt_i", "opt_f", "tgt")  # per-option arrays, flattened with the rows' option offsets


def deck_rows(obs, idx) -> dict:
    """exp 099: the rows' own deck lists, compact (pool card + 1 as int16, copies as int8), when the env gives them."""
    if "deck_i" not in obs:
        return {}
    return {"deck_i": obs["deck_i"][idx].astype(np.int16), "deck_n": obs["deck_n"][idx].astype(np.int8)}


class Store:
    """Ragged decision rows: tokens and options flattened with offsets; one row per decision."""

    KEYS = ["glo_f", "glo_i", "act", "logp", "value", "game", "seat", "ntok", "nopt"]

    def __init__(self):
        self.chunks = []  # dicts of arrays, one per env step

    def add(self, obs, idx, act, logp, value):
        ntok, nopt = obs["ntok"][idx], obs["nopt"][idx]
        T, O = int(ntok.max()), int(nopt.max())
        tm = np.arange(T)[None] < ntok[:, None]
        om = np.arange(O)[None] < nopt[:, None]
        self.chunks.append({
            "tok_f": obs["tok_f"][idx, :T][tm].astype(np.float16), "tok_i": obs["tok_i"][idx, :T][tm].astype(np.int16),
            "opt_i": obs["opt_i"][idx, :O][om].astype(np.int16), "opt_f": obs["opt_f"][idx, :O][om].astype(np.float16),
            "glo_f": obs["glo_f"][idx].copy(), "glo_i": obs["glo_i"][idx].astype(np.int16),
            "act": act.astype(np.int16), "logp": logp.astype(np.float32), "value": value.astype(np.float32),
            "game": obs["game"][idx].copy(), "seat": obs["seat"][idx].astype(np.int8),
            "ntok": ntok.astype(np.int16), "nopt": nopt.astype(np.int16), **deck_rows(obs, idx)})

    def build(self):
        """Concatenate chunks into one Batch."""
        return Batch({k: np.concatenate([c[k] for c in self.chunks]) for k in self.chunks[0]})


class Batch:
    def __init__(self, a: dict):
        self.a = a
        self.n = len(a["act"])
        self.tok_off = np.concatenate([[0], np.cumsum(a["ntok"].astype(np.int64))])
        self.opt_off = np.concatenate([[0], np.cumsum(a["nopt"].astype(np.int64))])

    def select(self, keep):
        """A new Batch of the rows where keep is true."""
        a = self.a
        rows = np.nonzero(keep)[0]
        tok_idx = _ranges(self.tok_off[rows], a["ntok"][rows])
        opt_idx = _ranges(self.opt_off[rows], a["nopt"][rows])
        out = {k: a[k][rows] for k in a if k not in ("tok_f", "tok_i") + OPT_RAGGED}
        out.update(tok_f=a["tok_f"][tok_idx], tok_i=a["tok_i"][tok_idx])
        out.update({k: a[k][opt_idx] for k in OPT_RAGGED if k in a})
        b = Batch(out)
        for k, v in self.__dict__.items():
            if k.startswith("x_"):
                setattr(b, k, v[rows])
        return b

    def tensors(self, rows, device):
        """Padded tensors for rows (a minibatch)."""
        return self.upload(self.tensors_host(rows), device)

    @staticmethod
    def upload(host, device):
        """Host arrays (tensors_host / packed_host) -> device tensors; other values (packed's att_shapes, opt_o) pass
        through. Exp 260 builds the host side in a worker thread, ahead of the device."""
        return {k: torch.from_numpy(np.ascontiguousarray(v)).to(device) if isinstance(v, np.ndarray) else v
                for k, v in host.items()}

    def tensors_host(self, rows):
        """tensors() before the copy to the device: numpy arrays only (no torch), safe off the main thread."""
        a = self.a
        ntok, nopt = a["ntok"][rows].astype(np.int64), a["nopt"][rows].astype(np.int64)
        # pad to fixed buckets so the GPU allocator sees few distinct shapes
        T = -(-int(ntok.max()) // 16) * 16
        O = -(-int(nopt.max()) // 8) * 8
        n = len(rows)
        tm = np.arange(T)[None] < ntok[:, None]
        om = np.arange(O)[None] < nopt[:, None]
        tok_idx = _ranges(self.tok_off[rows], ntok)
        opt_idx = _ranges(self.opt_off[rows], nopt)
        tf = np.zeros((n, T, a["tok_f"].shape[1]), np.float32)
        ti = np.zeros((n, T, a["tok_i"].shape[1]), np.int32)
        oi = np.zeros((n, O, a["opt_i"].shape[1]), np.int32)
        of = np.zeros((n, O, a["opt_f"].shape[1]), np.float32)
        tf[tm], ti[tm] = a["tok_f"][tok_idx], a["tok_i"][tok_idx]
        oi[om], of[om] = a["opt_i"][opt_idx], a["opt_f"][opt_idx]
        out = {"tok_f": tf, "tok_i": ti, "ntok": ntok.astype(np.int32), "glo_f": a["glo_f"][rows],
               "glo_i": a["glo_i"][rows].astype(np.int32), "opt_i": oi, "opt_f": of, "nopt": nopt.astype(np.int32)}
        if "deck_i" in a:  # exp 099
            out["deck_i"], out["deck_n"] = a["deck_i"][rows].astype(np.int32), a["deck_n"][rows].astype(np.float32)
        bi, oj = np.nonzero(om)  # row-major, the same order as torch's nonzero on the device
        out["opt_bi"], out["opt_oj"] = bi.astype(np.int64), oj.astype(np.int64)
        if a["glo_i"].shape[1] > inputs3.NI0:  # exp 271
            out.update(inputs3.host(out["glo_i"], ntok, np.arange(n) * T))
        return out

    def packed(self, rows, device, buckets=8, quant=2048, split_cost=0.0):
        """exp 273: Model.forward_packed's inputs for rows (see packed_host)."""
        return self.upload(self.packed_host(rows, buckets, quant, split_cost), device)

    def packed_host(self, rows, buckets=8, quant=2048, split_cost=0.0):
        """exp 273: rows (a minibatch) for Model.forward_packed: real tokens only, no [B, T] padding.
        Layout of the encoder's sequence (length L): rows' summary tokens 0..B-1, then every real token row by row
        (B + token offset), then filler up to a multiple of `quant` (few distinct shapes for the device). Attention
        buckets: rows in length order, split into `buckets` equal-count groups, each padded to its longest row
        (+1 for the summary token) rounded up to 8. Pointers, option sources/targets and each option's source card
        are resolved here to flat indices; a pointer past its row's tokens (the encoder writes none) reads none.
        split_cost > 0 (exp 259): at most `buckets` buckets with boundaries chosen by cost_split (attention cells plus
        split_cost cells' worth of overhead per bucket) instead of equal counts."""
        a = self.a
        rows = np.asarray(rows)
        B = len(rows)
        ntok, nopt = a["ntok"][rows].astype(np.int64), a["nopt"][rows].astype(np.int64)
        N, No = int(ntok.sum()), int(nopt.sum())
        toff = np.concatenate([[0], np.cumsum(ntok)])
        ooff = np.concatenate([[0], np.cumsum(nopt)])
        tok_idx = _ranges(self.tok_off[rows], ntok)
        opt_idx = _ranges(self.opt_off[rows], nopt)
        ti = a["tok_i"][tok_idx].astype(np.int64)
        tok_row = np.repeat(np.arange(B), ntok)
        # pointers (token + 1 within the row, 0 none) -> flat token + 1
        ptr = ti[:, [4, 5, 7]]
        inside = (ptr > 0) & (ptr <= ntok[tok_row][:, None])
        tok_ptr = np.where(inside, toff[tok_row][:, None] + ptr, 0)
        # attention buckets
        L = -(-(B + N) // quant) * quant
        order = np.argsort(ntok, kind="stable")
        shapes, pos = [], np.zeros(B, np.int64)   # pos: each row's first slot in the padded bucket layout
        P = 0
        if split_cost > 0:
            sizes = cost_split(ntok[order], buckets, split_cost, 8, att=True)
            groups = np.split(order, np.cumsum(sizes)[:-1])
        else:
            groups = np.array_split(order, max(1, min(buckets, B)))
        for grp in groups:
            if not len(grp):
                continue
            tk = -(-(int(ntok[grp].max()) + 1) // 8) * 8
            pos[grp] = P + np.arange(len(grp)) * tk
            shapes.append((len(grp), tk))
            P += len(grp) * tk
        back = np.full(L, P, np.int64)            # padded slot of each sequence position (P: a zero row)
        back[:B] = pos
        back[B:B + N] = pos[tok_row] + 1 + (np.arange(N) - toff[tok_row])
        att_idx = np.full(P, L, np.int64)         # sequence position of each padded slot (L: a zero row)
        att_idx[back[:B + N]] = np.arange(B + N)
        att_bias = np.full(P, -np.inf, np.float32)
        att_bias[back[:B + N]] = 0.0
        # options, row-major as Batch.tensors' (opt_bi, opt_oj)
        oi = a["opt_i"][opt_idx].astype(np.int64)
        bi = np.repeat(np.arange(B), nopt)
        oj = np.arange(No) - ooff[bi]
        rs = oi[:, [1, 2]]
        ok = (rs > 0) & (rs <= ntok[bi][:, None])
        opt_ptr = np.where(ok, toff[bi][:, None] + rs, 0)
        opt_card = np.where(ok[:, 0], ti[np.maximum(toff[bi] + rs[:, 0] - 1, 0) % max(N, 1), 0], 0)
        out = {"tok_f": a["tok_f"][tok_idx].astype(np.float32), "tok_i": ti.astype(np.int32), "tok_ptr": tok_ptr,
               "tok_row": tok_row, "ntok": ntok.astype(np.int32), "glo_f": a["glo_f"][rows],
               "glo_i": a["glo_i"][rows].astype(np.int32), "nopt": nopt.astype(np.int32),
               "opt_i": oi.astype(np.int32), "opt_f": a["opt_f"][opt_idx].astype(np.float32), "opt_bi": bi,
               "opt_oj": oj, "opt_ptr": opt_ptr, "opt_card": opt_card, "att_idx": att_idx, "att_bias": att_bias,
               "att_back": back}
        if "deck_i" in a:  # exp 099
            out["deck_i"], out["deck_n"] = a["deck_i"][rows].astype(np.int32), a["deck_n"][rows].astype(np.float32)
        if a["glo_i"].shape[1] > inputs3.NI0:  # exp 271
            out.update(inputs3.host(out["glo_i"], ntok, toff[:-1]))
        out["att_shapes"] = shapes
        out["opt_o"] = -(-int(nopt.max()) // 8) * 8
        return out


class DeviceRows:
    """Exp 206 (--data-device): one update's rows resident on the training device, ragged as stored, so a length chunk
    is padded by a gather there instead of numpy on the learner's one CPU thread plus ~20 copies (train_distill's
    GpuData, exp 183: 1.36x on a Colab L4). ob(rows) returns exactly Batch.tensors(rows)'s values; the host keeps only
    ntok / nopt, to plan shapes and the real-option positions without waiting on the device. row_arrays: the update's
    per-row targets (host numpy, one value per row), read back per chunk with row(name)."""

    def __init__(self, batch: "Batch", dev, **row_arrays):
        a = batch.a

        def put(x):
            return torch.from_numpy(np.ascontiguousarray(x)).to(dev)
        self.dev = dev
        self.ntok_h, self.nopt_h = a["ntok"].astype(np.int64), a["nopt"].astype(np.int64)
        self.glo_i_h = a["glo_i"] if a["glo_i"].shape[1] > inputs3.NI0 else None  # exp 271
        self.tok_off, self.opt_off = put(batch.tok_off[:-1]), put(batch.opt_off[:-1])
        self.tab = {"tok_f": put(a["tab_f"]), "tok_i": put(a["tab_i"])} if "tok_at" in a else {}   # --token-table
        self.flat = {k: put(a[k]) for k in (*(("tok_at",) if self.tab else ("tok_f", "tok_i")), "opt_i", "opt_f")}   # float16 / int16 as stored
        self.r = {"ntok": put(a["ntok"].astype(np.int32)), "nopt": put(a["nopt"].astype(np.int32)),
                  "glo_f": put(a["glo_f"]), "glo_i": put(a["glo_i"].astype(np.int32))}
        if "deck_i" in a:  # exp 099
            self.r["deck_i"], self.r["deck_n"] = put(a["deck_i"].astype(np.int32)), put(a["deck_n"].astype(np.float32))
        self.t = {k: put(v) for k, v in row_arrays.items()}
        self.ar = torch.arange(max(int(self.ntok_h.max()), int(self.nopt_h.max())) + 16, device=dev)

    def rows(self, part):
        """The chunk's row numbers on the device: ob() and row() take them."""
        return torch.from_numpy(np.asarray(part, np.int64)).to(self.dev, non_blocking=True)

    def row(self, name, idx):
        return self.t[name].index_select(0, idx)

    def _pad(self, off, lens, width, idx, keys, kinds):
        ar = self.ar[:width][None]
        m = ar < lens[:, None]
        at = torch.where(m, off.index_select(0, idx)[:, None] + ar, 0)
        m = m.unsqueeze(-1)
        src = self.flat
        if self.tab and keys[0] == "tok_f":
            src, at = self.tab, src["tok_at"][at].long()
        return [(src[k][at] * m).to(t) for k, t in zip(keys, kinds)]

    def ob(self, part, idx):
        nt, no = self.ntok_h[part], self.nopt_h[part]
        T, O = -(-int(nt.max()) // 16) * 16, -(-int(no.max()) // 8) * 8   # as Batch.tensors_host
        r = {k: v.index_select(0, idx) for k, v in self.r.items()}
        tf, ti = self._pad(self.tok_off, r["ntok"], T, idx, ("tok_f", "tok_i"), (torch.float32, torch.int32))
        oi, of = self._pad(self.opt_off, r["nopt"], O, idx, ("opt_i", "opt_f"), (torch.int32, torch.float32))
        bi = np.repeat(np.arange(len(part), dtype=np.int64), no)   # row-major real options, from the host's counts
        oj = _ranges(np.zeros(len(part), np.int64), no)
        pos = torch.from_numpy(np.stack([bi, oj])).to(self.dev, non_blocking=True)
        out = {"tok_f": tf, "tok_i": ti, "opt_i": oi, "opt_f": of, "opt_bi": pos[0], "opt_oj": pos[1], **r}
        if self.glo_i_h is not None:  # exp 271
            x3 = inputs3.host(self.glo_i_h[part], nt, np.arange(len(part)) * T)
            out.update({k: torch.from_numpy(v).to(self.dev, non_blocking=True) for k, v in x3.items()})
        return out


def cost_split(lens, kmax, lam, quant, att=True, gamma=256.0):
    """Exp 259: group sizes splitting rows sorted by length (lens ascending) into at most kmax contiguous groups that
    minimise the sum over groups of lam + cost(group), exactly (dynamic programme over the distinct rounded lengths).
      att=True  (273's packed attention buckets): n * q^2, q = longest row + 1 (its summary token) rounded up to quant
      att=False (padded length chunks):           n * q * (1 + q / gamma), q = longest row rounded up to quant; gamma
                                                  = a padded token slot's linear-layer cost in attention cells
                                                  (d 64, ff 128: ~256)
    lam: one group's fixed cost (its launches) in the same units. Boundaries fall only where the rounded length
    changes (splitting rows of one rounded length saves nothing)."""
    lens = np.asarray(lens, np.int64)
    if len(lens) == 0:
        return []
    qv = -(-(lens + (1 if att else 0)) // quant) * quant
    u, cnt = np.unique(qv, return_counts=True)   # lens ascending -> qv ascending, groups in order
    G = len(u)
    cum = np.concatenate([[0], np.cumsum(cnt)]).astype(np.float64)
    uf = u.astype(np.float64)
    unit = uf * uf if att else uf * (1 + uf / gamma)
    K = max(1, min(int(kmax), G))
    INF = float("inf")
    best = np.full((K + 1, G + 1), INF)       # best[k, j]: groups 0..j-1 in k contiguous groups
    arg = np.zeros((K + 1, G + 1), np.int64)
    best[0, 0] = 0.0
    for k in range(1, K + 1):
        for j in range(k, G + 1):
            i = np.arange(k - 1, j)              # the last group covers distinct values i..j-1
            c = best[k - 1, i] + lam + (cum[j] - cum[i]) * unit[j - 1]
            t = int(np.argmin(c))
            best[k, j], arg[k, j] = c[t], i[t]
    k = int(np.argmin(best[1:, G])) + 1
    cuts, j = [], G
    while k > 0:
        i = arg[k, j]
        cuts.append(int(cum[j] - cum[i]))
        j, k = i, k - 1
    return cuts[::-1]


def _ranges(starts, lens):
    lens = lens.astype(np.int64)
    if lens.sum() == 0:
        return np.zeros(0, np.int64)
    offs = np.repeat(starts - np.concatenate([[0], np.cumsum(lens)[:-1]]), lens)
    return offs + np.arange(lens.sum())


@torch.inference_mode()
def act(model, obs, device, greedy=False):
    """Choose for every active slot. Returns (idx, actions, logp, value)."""
    idx = np.nonzero(obs["active"])[0]
    if len(idx) == 0:
        return idx, np.zeros(0, np.int32), np.zeros(0, np.float32), np.zeros(0, np.float32)
    logits, value = model(to_tensors(obs, idx, device))
    logp_all = torch.log_softmax(logits.float(), -1)
    if greedy:
        a = logits.argmax(-1)
    else:
        a = torch.distributions.Categorical(logits=logp_all).sample()
    lp = logp_all.gather(1, a[:, None]).squeeze(1)
    return idx, a.cpu().numpy().astype(np.int32), lp.cpu().numpy(), value.float().cpu().numpy()


class SelfPlay:
    """Keeps an Env running across iterations; collect() returns finished games' rows with returns attached."""

    def __init__(self, env: Env, device):
        self.env, self.device = env, device
        self.obs = env.reset()
        self.pending = Store()
        self.results = {}  # game id -> (winner seat or -1, end code, turns)
        self.lands = LandDrops()

    def collect(self, model, games: int):
        env, B = self.env, self.env.B
        done = 0
        steps = 0
        acts = np.zeros(B, np.int32)
        while done < games:
            idx, a, lp, v = act(model, self.obs, self.device)
            if len(idx) == 0:
                break
            self.lands.see(self.obs, idx, a)
            self.pending.add(self.obs, idx, a, lp, v)
            acts[:] = 0
            acts[idx] = a
            self.obs = env.step(acts)
            steps += 1
            ended = np.nonzero(self.obs["end_game"] >= 0)[0]
            for i in ended:
                self.results[int(self.obs["end_game"][i])] = (int(self.obs["end_winner"][i]),
                                                              int(self.obs["end_code"][i]), int(self.obs["end_turns"][i]))
            done += len(ended)
        batch = self.pending.build()
        fin = np.array([g in self.results for g in batch.a["game"]])
        train = batch.select(fin)
        rest = batch.select(~fin)
        self.pending = Store()
        if rest.n:
            self.pending.chunks.append(rest.a)
        res = [self.results.pop(int(g)) for g in np.unique(train.a["game"])]
        return train, res, steps


class LandDrops:
    """Behaviour check: of the turns where a player could play a land, how often did they?"""

    def __init__(self):
        self.turns = {}  # (game, seat, turn) -> [could, did]
        self.packed = []  # exp 331: see_packed's arrays, counted by rate()
        self.lock = threading.Lock()   # rate() empties that list on another thread

    def see(self, obs, idx, a):
        oi = obs["opt_i"]
        turn = np.rint(obs["glo_f"][idx, 0] * 20).astype(int)
        for j, i in enumerate(idx):
            kinds = oi[i, :obs["nopt"][i], 0]
            if (kinds == AK_PLAY_LAND).any():
                k = (int(obs["game"][i]), int(obs["seat"][i]), int(turn[j]))
                t = self.turns.setdefault(k, [1, 0])
                if kinds[a[j]] == AK_PLAY_LAND:
                    t[1] = 1

    def see_packed(self, rows, act):
        """Exp 331: see() for rows in the trainer's packed form (every row's real options one after another). Only the
        rows where a land could be played are kept; rate() counts them."""
        nopt = rows["nopt"].astype(np.int64)
        land = rows["opt_i"][:, 0] == AK_PLAY_LAND
        first = np.cumsum(nopt) - nopt
        could = np.flatnonzero(np.bincount(np.repeat(np.arange(len(nopt)), nopt)[land], minlength=len(nopt)))
        seen = (rows["game"][could], rows["seat"][could], np.rint(rows["glo_f"][could, 0] * 20).astype(int),
                land[first[could] + act[could].astype(np.int64)])
        with self.lock:
            self.packed.append(seen)

    def rate(self, reset=True):
        with self.lock:
            packed, self.packed = self.packed, []
        for p in packed:
            for g, s, t, did in zip(*(x.tolist() for x in p)):
                v = self.turns.setdefault((g, s, t), [1, 0])
                v[1] |= did
        turns = self.turns
        if reset:
            self.turns = {}
        did = [v[1] for v in list(turns.values())]   # a copy first: the collector threads add turns meanwhile (206's rehearsal)
        return sum(did) / len(did) if did else float("nan")


def _all_scored(score, deals):
    """Every deal must have reported its end; a missing one used to count silently as a draw (054 check1s2)."""
    missing = [i for i in range(len(deals)) if i not in score]
    if missing:
        raise RuntimeError(f"{len(missing)} of {len(deals)} deals reported no end (first: {missing[:5]})")


def evaluate(model, decks, deals, opp, device, batch=256, greedy=False, pairs_of=None, behaviour=False, extra=None):
    """Play fixed deals against a built-in opponent; deals are (a, b, seed, learner seat).
    Returns the model's score (win 1, draw/stall 0.5, loss 0), per-pair scores and the land-drop rate."""
    env = Env(decks, batch=batch, opp=opp, deals=deals, mulligans=2, extra=extra)
    obs = env.reset()
    score, win = {}, {}
    lands = LandDrops()
    beh = Behaviour(env.spec, env.cards()) if behaviour else None
    acts = np.zeros(batch, np.int32)
    while True:
        idx, a, _, _ = act(model, obs, device, greedy=greedy)
        if len(idx) == 0 and not obs["active"].any():
            break
        lands.see(obs, idx, a)
        if beh is not None:
            beh.see(obs, idx, a)
        acts[:] = 0
        acts[idx] = a
        obs = env.step(acts)
        for i in np.nonzero(obs["end_game"] >= 0)[0]:
            d, w, c, s = int(obs["end_deal"][i]), int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_seat"][i])
            score[d] = 1.0 if (c == END_NATURAL and w == s) else 0.0 if c == END_NATURAL else 0.5
            win[d] = w if c == END_NATURAL else -1
    env_stats = env.stats()
    env.close()
    _all_scored(score, deals)
    deck_results.record(decks, deals, win, opp)
    s = np.array([score.get(i, 0.5) for i in range(len(deals))])
    pair = s.reshape(-1, 2).mean(1) if len(s) % 2 == 0 else s
    m = pair.mean()
    ci = 1.96 * pair.std(ddof=1) / np.sqrt(len(pair)) if len(pair) > 1 else float("nan")
    out = {"score": float(m), "ci95": float(ci), "games": len(score), "land_drop": lands.rate()}
    if beh is not None:
        out["behaviour"] = beh.report()
    out["env_stats"] = env_stats
    out["breakdown"] = [int((pair == 1).sum()), int(((pair > 0) & (pair < 1)).sum()), int((pair == 0).sum())]  # sweep, split, loss
    return out


@torch.no_grad()
def answer_search(env, models, obs, device):
    """Fill env.sbuf for every active row from models[model id]. Returns the number of rows evaluated."""
    idx = np.nonzero(obs["active"])[0]
    sb = env.sbuf
    for m in (0, 1):
        rows = idx[sb["model"][idx] == m]
        if len(rows) == 0:
            continue
        logits, value = models[m](to_tensors(obs, rows, device))
        lg = torch.nan_to_num(logits.float(), neginf=-30.0).clamp(min=-30.0).cpu().numpy()
        w = min(lg.shape[1], sb["logits"].shape[1])
        sb["logits"][rows, :w] = lg[:, :w]
        sb["value"][rows] = value.float().cpu().numpy()
    return len(idx)


def evaluate_search(models, decks, deals, opp, device, batch=128, extra=None):
    """Play fixed deals in search mode (extra carries sims, opp_model_sims, opp_belief, ...): models[0] plays the
    deal's learner seat, models[1] the other seat when opp is OPP_SELF. Returns the learner's paired score."""
    cfg = {"search": True}
    cfg.update(extra or {})
    env = Env(decks, batch=batch, opp=opp, deals=deals, mulligans=2, extra=cfg)
    env.bind_search()
    obs = env.search_reset()
    score, win, evals, steps = {}, {}, 0, 0
    while True:
        ends = np.nonzero(obs["end_game"] >= 0)[0]
        for i in ends:
            d, w, c, s = int(obs["end_deal"][i]), int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_seat"][i])
            score[d] = 1.0 if (c == END_NATURAL and w == s) else 0.0 if c == END_NATURAL else 0.5
            win[d] = w if c == END_NATURAL else -1
        if not obs["active"].any() and len(ends) == 0:
            break
        evals += answer_search(env, models, obs, device)
        steps += 1
        obs = env.search_step()
    st = env.stats()
    env.close()
    _all_scored(score, deals)
    deck_results.record(decks, deals, win, opp)
    sc = np.array([score.get(i, 0.5) for i in range(len(deals))])
    pair = sc.reshape(-1, 2).mean(1)
    ci = 1.96 * pair.std(ddof=1) / np.sqrt(len(pair)) if len(pair) > 1 else float("nan")
    return {"score": float(pair.mean()), "ci95": float(ci), "games": len(score),
            # exp 245: per-game (learner's 0 / 0.5 / 1, deal order) and per-pair scores, so pooled scores need not be
            # rebuilt from the breakdown (whose "split" also holds draw pairs of 0.25 and 0.75)
            "game_scores": sc.tolist(), "pair_scores": pair.tolist(),
            "breakdown": [int((pair == 1).sum()), int(((pair > 0) & (pair < 1)).sum()), int((pair == 0).sum())],
            "model_evals": evals, "steps": steps, "env_stats": st}


def paired_deals(n_pairs, n_decks, seed, pairs=None):
    """n_pairs seat-swapped deals: the same decks and seed with the model in seat 0, then in seat 1."""
    rng = np.random.default_rng(seed)
    out = []
    for k in range(n_pairs):
        if pairs:
            a, b = pairs[rng.integers(len(pairs))]
        else:
            a, b = rng.integers(n_decks), rng.integers(n_decks)
        s = int(rng.integers(1, 2**62))
        out += [(int(a), int(b), s, 0), (int(a), int(b), s, 1)]
    return out


__all__ = ["Store", "Batch", "SelfPlay", "evaluate", "paired_deals", "act", "OPP_HBOT", "OPP_RANDOM"]


def head_to_head(model_a, model_b, decks, deals, device, batch=256, greedy=False, extra=None):
    """Model A vs model B on fixed deals (a, b, seed, seat of A). Returns A's paired score and its breakdown
    (per pair of seat-swapped deals: sweep = A won both, split, loss = B won both)."""
    from env import OPP_SELF
    env = Env(decks, batch=batch, opp=OPP_SELF, deals=deals, mulligans=2, extra=extra)  # extra: e.g. inputs (exp 193)
    seat_a = np.array([d[3] for d in deals])
    obs = env.reset()
    score, win = {}, {}
    acts = np.zeros(batch, np.int32)
    while obs["active"].any():
        idx = np.nonzero(obs["active"])[0]
        is_a = obs["seat"][idx] == seat_a[obs["deal"][idx]]
        acts[:] = 0
        for model, rows in ((model_a, idx[is_a]), (model_b, idx[~is_a])):
            if len(rows):
                sub = {k: v for k, v in obs.items()}
                mask = np.zeros(batch, np.int32)
                mask[rows] = 1
                sub["active"] = mask
                r, a, _, _ = act(model, sub, device, greedy=greedy)
                acts[r] = a
        obs = env.step(acts)
        for i in np.nonzero(obs["end_game"] >= 0)[0]:
            d, w, c, s = int(obs["end_deal"][i]), int(obs["end_winner"][i]), int(obs["end_code"][i]), int(obs["end_seat"][i])
            score[d] = 1.0 if (c == END_NATURAL and w == s) else 0.0 if c == END_NATURAL else 0.5
            win[d] = w if c == END_NATURAL else -1
    env.close()
    # exp 239: a seat-swapped pair whose decks the engine refuses to pair (Env skips the deal; ~1.5% of MH3 held-out
    # pairs) reports neither game: drop that pair, as avg_201 does (62901f538c). A pair missing one game still raises.
    both = [k for k in range(len(deals) // 2) if 2 * k not in score and 2 * k + 1 not in score
            and deals[2 * k][:3] == deals[2 * k + 1][:3]]
    gone = set(both)
    missing = [i for i in range(len(deals)) if i not in score and i // 2 not in gone]
    if missing:
        raise RuntimeError(f"{len(missing)} of {len(deals)} deals reported no end (first: {missing[:5]})")
    deck_results.record(decks, deals, win, "self")
    s = np.array([score.get(i, 0.5) for i in range(len(deals))]).reshape(-1, 2)
    pair = s.mean(1)[[k for k in range(len(deals) // 2) if k not in gone]]
    return {"score": float(pair.mean()), "ci95": float(1.96 * pair.std(ddof=1) / np.sqrt(len(pair))),
            "sweep": int((pair == 1).sum()), "split": int((pair == 0.5).sum()), "loss": int((pair == 0).sum()),
            "pairs": len(pair), "refused": len(gone)}


class Behaviour:
    """Behaviour checks on the model's own decisions (measurement only; nothing here feeds training).

    - etb_hold: for creatures whose enters trigger removes an opponent's permanent, how often it casts one when the
      opponent has a creature vs when the opponent has none (holding it for a target shows as a lower second rate).
    - removal_aim: when a removal effect picks among opponent creatures, how often it hits the most powerful one,
      against the rate a random pick would.
    - curve: of its own turns 1-6 with a castable spell in hand, how often it cast at least one.
    """

    def __init__(self, spec, tables):
        c, ops = tables, spec["ops"]
        rem = np.isin(c["ins_i"][..., 0], list(ops.values())) & np.isin(c["ins_i"][..., 1], [2, 3, 4])  # targets 0-2
        not_mine = c["ab_i"][..., 5] != 2                                                                   # CtrlYou+1
        kinds, trigs = spec["kinds"], spec["trigs"]
        creature = c["card_f"][:, 1] > 0
        spell = (c["ab_i"][..., 0] == kinds["Spell"]) & not_mine
        etb = (c["ab_i"][..., 0] == kinds["Triggered"]) & (c["ab_i"][..., 1] == trigs["ETB"]) & not_mine
        # pool id + 1 = token card id
        self.etb = np.concatenate([[False], (rem.any(-1) & etb).any(1) & creature])
        self.removal = np.concatenate([[False], (rem.any(-1) & spell).any(1) & ~creature]) | self.etb
        self.creature = np.concatenate([[False], creature])
        self.names = ["-"] + spec["names"]
        self.etb_cast = {True: [0, 0], False: [0, 0]}  # opp has creature -> [chances, casts]
        self.aim = [0, 0, 0.0]                          # choices, hit the most powerful, random expectation
        self.turns = {}

    def see(self, obs, idx, a):
        for j, i in enumerate(idx):
            n = obs["nopt"][i]
            oi = obs["opt_i"][i, :n]
            ti = obs["tok_i"][i, :obs["ntok"][i]]
            tf = obs["tok_f"][i, :obs["ntok"][i]]
            cid = ti[:, 0]
            opp_cre = (ti[:, 1] == 2) & (ti[:, 2] == 1) & self.creature[cid]
            kinds = oi[:, 0]
            src_card = np.where(oi[:, 1] > 0, cid[np.maximum(oi[:, 1] - 1, 0)], 0)
            chosen = a[j]
            # ETB removal: cast it or not, by whether the opponent has a creature
            etb_opts = (kinds == 2) & self.etb[src_card]
            if etb_opts.any():
                t = self.etb_cast[bool(opp_cre.any())]
                t[0] += 1
                t[1] += int(etb_opts[chosen])
            # removal aim
            gi = obs["glo_i"][i]
            if gi[0] == 4 and self.removal[gi[3]]:
                tgt = np.where(oi[:, 2] > 0, oi[:, 2] - 1, -1)
                cand = (kinds == 7) & (tgt >= 0)
                cand[cand] &= opp_cre[tgt[cand]]
                if cand.sum() >= 2 and cand[chosen]:
                    pw = np.full(n, -99.0)
                    pw[cand] = tf[tgt[cand], 19]
                    self.aim[0] += 1
                    self.aim[1] += int(pw[chosen] >= pw.max() - 1e-6)
                    self.aim[2] += (pw >= pw.max() - 1e-6).sum() / cand.sum()
            # curve: own turn, castable spell from hand
            if obs["glo_f"][i, 1] == 1:
                turn = int(round(obs["glo_f"][i, 0] * 20))
                hand_cast = (kinds == 2) & (oi[:, 1] > 0)
                hand_cast[hand_cast] &= ti[oi[hand_cast, 1] - 1, 1] == 1
                if hand_cast.any() and turn <= 12:
                    k = (int(obs["game"][i]), int(obs["seat"][i]), turn)
                    t = self.turns.setdefault(k, [0])
                    t[0] |= int(hand_cast[chosen])

    def report(self):
        y, n = self.etb_cast[True], self.etb_cast[False]
        return {"etb_cast_with_target": y[1] / max(y[0], 1), "etb_cast_no_target": n[1] / max(n[0], 1),
                "etb_chances": [y[0], n[0]],
                "aim_best": self.aim[1] / max(self.aim[0], 1), "aim_random": self.aim[2] / max(self.aim[0], 1),
                "aim_choices": self.aim[0],
                "curve_cast_turns": float(np.mean([v[0] for v in self.turns.values()])) if self.turns else float("nan"),
                "etb_cards": [self.names[k] for k in np.nonzero(self.etb)[0]]}
