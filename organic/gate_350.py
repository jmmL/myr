"""Experiments 350 and 384 (stage 1), one check: does scoring every move, or a value that sees the hidden cards, make the
policy gradient steadier? Nothing is trained for play and nothing is exported. Method and marks, fixed before any game was
recorded: experiments/2026-12-26_350_score-every-move.md sections 3 and 3a, experiments/2026-12-29_384_privileged-critic.md 2a.

  gate_350.py collect --set fdn --fit-games 10000 --grad-games 500 --out DIR
  gate_350.py prep    --out DIR                    # the frozen network's vectors for every kept row
  gate_350.py pack    --out DIR                    # the fitting rows as shared files
  gate_350.py fit     --out DIR --net pub|hid|pub_plant|hid_plant
  gate_350.py values  --out DIR                    # every helper's numbers on the measured games
  gate_350.py grad    --out DIR --part 0 --parts 4
  gate_350.py times   --out DIR                    # what a helper adds to an update, on an idle machine
  gate_350.py report  --out DIR

Grades (advantages) of one player's decisions t = 0..T-1, with the helper's position value V, its move terms u(s, a) (average zero
under the network's odds) and Q = V + u; W = the sum of the opponent's own move terms between this player's decisions:
  A_t = u_t + sum_k lam^k (r_{t+k} + V_{t+k+1} - Q_{t+k} + W_{t+k}),   V_T = the result.
u = 0 is today's gae(); W = 0 is version (a), W real is version (b); r is zero except in the planted check.
Seeds: planted random functions 350384, sketches 350385, resampling 350386.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from env import Env, END_NATURAL, OPP_SELF, build_info  # noqa: E402
import torch  # noqa: E402
import torch.nn as nn  # noqa: E402
import torch.nn.functional as F  # noqa: E402
import train_a4 as T  # noqa: E402
from model import Model, ModelConfig  # noqa: E402
from rollout import Batch  # noqa: E402

LAM = 0.95
LIB_NEXT = 10            # upcoming draws read one by one, in order; the rest of a library is read as one average
SETS = ("fdn", "mh3")
RAGGED_T, RAGGED_O = ("tok_f", "tok_i"), ("opt_i", "opt_f", "tgt")


# ---------------------------------------------------------------- statistics (from 272's gate_272.py)

class Acc:
    """Per-game gradient statistics: exact sum and per-game Gram matrix (C x C) of the grades' gradients, and a count sketch
    of each for resampling the mean term."""

    def __init__(self, comps, m, n_max):
        self.comps, C = list(comps), len(comps)
        self.sum, self.n = None, 0
        self.gram = np.zeros((n_max, C, C))
        self.sk = np.zeros((n_max, C, m), np.float32)

    def add(self, G, sk):
        self.sum = G.copy() if self.sum is None else self.sum + G
        self.gram[self.n] = G @ G.T
        self.sk[self.n] = sk
        self.n += 1


def trvar(q, m2, n):
    """Trace of the covariance of one game's gradient. q: each game's squared norm; m2: squared norm of the sum."""
    return (q.sum() - m2 / n) / (n - 1)


def boot_weights(n, B, rng):
    return rng.multinomial(n, np.full(n, 1.0 / n), size=B).astype(np.float64)


# ---------------------------------------------------------------- grades

def sequences(game, seat):
    """Row indices of every (game, seat) in play order, and each row's place in its game. Rows arrive in play order."""
    order = np.argsort(game, kind="stable")
    cut = np.nonzero(np.diff(game[order]))[0] + 1
    return np.split(order, cut)


def outcomes(res, game, seat):
    w = np.array([res[int(g)][0] if res[int(g)][1] == END_NATURAL else -1 for g in game])
    return np.where(w < 0, 0.0, np.where(w == seat, 1.0, -1.0))


def grades(game, seat, R, V, u=None, lam=LAM, opp=False, r=None):
    """The grade of every row (see the top of the file). R: each row's result from its own seat."""
    n = len(V)
    u = np.zeros(n) if u is None else u.astype(np.float64)
    r = np.zeros(n) if r is None else r.astype(np.float64)
    V = V.astype(np.float64)
    out = np.empty(n)
    for rows in sequences(game, seat):
        st, uu = seat[rows].tolist(), u[rows].tolist()
        nxt = [None, None]       # V of that seat's next decision
        run = [0.0, 0.0]         # sum_k lam^k (...) from that seat's next decision on
        W = [0.0, 0.0]           # the other seat's move terms since then, going backwards
        for j in range(len(rows) - 1, -1, -1):
            i, s, x = rows[j], st[j], uu[j]
            v1 = R[i] if nxt[s] is None else nxt[s]
            run[s] = r[i] + v1 - (V[i] + x) + (W[s] if opp else 0.0) + lam * run[s]
            out[i] = x + run[s]
            nxt[s], W[s] = V[i], 0.0
            W[1 - s] += x
    return out


# ---------------------------------------------------------------- the planted rewards

def plant_tables(n_cards):
    """Fixed random payments: per card moved with, per kind of move, per card drawn."""
    g = np.random.default_rng(350384)
    q = lambda k: np.r_[0.0, g.standard_normal(k - 1)]
    return {"kind": g.standard_normal(256), "card": q(n_cards), "draw": q(n_cards)}


def plants(a, tab):
    """Per row, from its own seat: g = the payment of the move played less its average under the network's odds; mv, dr = what
    this player is paid between this decision and their next (own move less the opponent's moves; own draws less theirs)."""
    nopt = a["nopt"].astype(np.int64)
    oo = np.r_[0, np.cumsum(nopt)]
    to = np.r_[0, np.cumsum(a["ntok"].astype(np.int64))]
    row = np.repeat(np.arange(len(nopt)), nopt)
    src = a["opt_i"][:, 1].astype(np.int64)
    card = np.where(src > 0, a["tok_i"][np.maximum(to[row] + src - 1, 0) % len(a["tok_i"]), 0], 0)
    pay = tab["kind"][a["opt_i"][:, 0].astype(np.int64) % 256] + tab["card"][card]
    pi = np.exp(a["tgt"].astype(np.float64))
    pi /= np.add.reduceat(pi, oo[:-1])[row]
    mean = np.add.reduceat(pi * pay, oo[:-1])
    pay = pay - mean[row]
    g = pay[oo[:-1] + a["act"]]
    mv, dr = np.zeros(len(g)), np.zeros(len(g))
    nl = {k: (a[k] > 0).sum(1) for k in ("own_lib", "opp_lib")}
    cum = {k: np.c_[np.zeros(len(g)), np.cumsum(tab["draw"][a[k]], 1)] for k in nl}
    for rows in sequences(a["game"], a["seat"]):
        last = [None, None]
        for i in rows.tolist():
            s = int(a["seat"][i])
            p = last[s]
            if p is not None:
                for k, sign in (("own_lib", 1.0), ("opp_lib", -1.0)):
                    dr[p] += sign * cum[k][p, max(0, nl[k][p] - nl[k][i])]
            last[s] = i
            mv[i] += g[i]
            if last[1 - s] is not None:
                mv[last[1 - s]] -= g[i]
    return pay, g, mv, dr


# ---------------------------------------------------------------- collect

def make_env(args, name, seed):
    decks = sorted(glob.glob(f"{args.decks}/{name}/*.json"))
    env = Env(decks, batch=args.slots, seed=seed, opp=OPP_SELF,
              extra=dict(search=True, record=True, go_net=[args.go_net] * 2, go_threads=args.go_threads, split_seats=False,
                         all_options=True, opp_all_options=True, keep_hand=[True, True]))
    env.bind_search()
    env.bind_record()
    env.bind_record_act()
    env.bind_record_q()
    env.bind_peek()
    env.PEEK_LIB = 48        # the patched engine gives whole libraries (organic/patches/peek-library)
    env.bind_peek_lib()
    env.unused_target = env.rbuf["target"]   # the engine still writes here: it must not be freed
    env.rbuf["target"] = env.rbuf["logpi"]   # the collector then keeps every option's log-odds as "tgt"
    return env, decks


def take_rows(a, rows):
    b = Batch(a).select(np.isin(np.arange(len(a["act"])), rows))
    return b.a


def collect(args):
    env, decks = make_env(args, args.set, args.seed)
    c = T.Collector(args.set, env, 0, args.chunk * 3, True)
    c.tgt_dtype = np.float32
    c.start()
    tab = plant_tables(env.spec["dims"]["cards"] + 1)
    rng = np.random.default_rng(args.seed)
    keep = ("ntok nopt act logp value seat game tok_f tok_i opt_i opt_f tgt glo_f glo_i deck_i deck_n opp_hand own_lib "
            "opp_lib").split()
    done, part, t0 = 0, 0, time.time()
    # fitting games first: the games that end first are short ones
    for phase, want in (("fit", args.fit_games), ("grad", args.grad_games)):
        got = 0
        while got < want:
            while c.finished() < min(args.chunk, want - got):
                if c.error:
                    raise c.error
                time.sleep(0.1)
            b, res = c.take()
            a = {k: b.a[k] for k in keep}
            ug = np.unique(a["game"])
            if len(ug) > want - got:
                ug = ug[:want - got]
                a = take_rows(a, np.nonzero(np.isin(a["game"], ug))[0])
            R = outcomes(res, a["game"], a["seat"])
            base = grades(a["game"], a["seat"], R, a["value"])
            want_gae = T.gae({"value": a["value"], "game": a["game"], "seat": a["seat"]}, res, LAM)[0]
            assert np.abs(base - want_gae).max() < 1e-5, "grades() differs from the trainer's gae()"
            pay, g, mv, dr = plants(a, tab)
            Z = np.zeros(len(R))
            a.update(R=R, adv=base, pay=pay, g=g, mv=mv, dr=dr,
                     mv_ret=grades(a["game"], a["seat"], Z, Z, lam=1.0, r=mv), dr_ret=grades(a["game"], a["seat"], Z, Z, lam=1.0, r=dr),
                     mv_adv=grades(a["game"], a["seat"], Z, Z, r=mv), dr_adv=grades(a["game"], a["seat"], Z, Z, r=dr))
            first = np.unique(a["game"] * 2 + a["seat"], return_index=True)[1]
            a["first"] = np.zeros(len(R), bool)
            a["first"][first] = True
            if phase == "fit":
                o = np.lexsort((rng.random(len(R)), a["game"]))
                gs = a["game"][o]
                st = np.r_[0, np.nonzero(np.diff(gs))[0] + 1]
                rank = np.arange(len(o)) - np.repeat(st, np.diff(np.r_[st, len(o)]))
                sel = np.sort(o[rank < args.k_rows])
                pay_a = a.pop("pay")
                bb = Batch({**a})
                idx = np.concatenate([np.arange(bb.opt_off[i], bb.opt_off[i + 1]) for i in sel])
                a = take_rows(a, sel)
                a["pay"] = pay_a[idx]
            np.savez(Path(args.out) / f"{phase}_{args.set}_{args.seed}_{part:03d}.npz", **a)
            part += 1
            got += len(ug)
            done += len(ug)
            print(json.dumps({"set": args.set, "phase": phase, "games": got, "rows": len(a["act"]),
                              "s": round(time.time() - t0)}), flush=True)
    c.halt = True
    c.join()
    json.dump({"games": done, "wall_s": time.time() - t0, "build": build_info(decks)}, open(Path(args.out) / f"collect_{args.set}_{args.seed}.json", "w"))


# ---------------------------------------------------------------- the frozen network

def load_net(args):
    decks = sorted(glob.glob(f"{args.decks}/fdn/*.json"))[:2]
    env = Env(decks, batch=1)
    ck = torch.load(args.net_pt, map_location="cpu", weights_only=False)
    m = Model(env.spec, env.cards(), ModelConfig(**ck["cfg"]))
    m.load_state_dict(ck["state"])
    env.close()
    return m


def load_part(path):
    with np.load(path) as z:
        return {k: z[k] for k in z.files}


def concat(parts):
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}


@torch.no_grad()
def features(m, a, bs=512):
    """Frozen vectors: every token's and every option's (ragged, float16), the summary [hg, hpool]."""
    m.eval()
    m.set_cache()
    got = {}
    hooks = [m.out_norm.register_forward_hook(lambda _m, _i, o: got.__setitem__("h", o)),
             m.score.register_forward_pre_hook(lambda _m, i: got.__setitem__("o", i[0])),
             m.value.register_forward_pre_hook(lambda _m, i: got.__setitem__("x", i[0]))]
    hv = m.value[0].register_forward_pre_hook(lambda _m, i: got.__setitem__("x", i[0]))
    b = Batch(a)
    d = m.cfg.d
    tok = np.zeros((b.tok_off[-1], d), np.float16)
    opt = np.zeros((b.opt_off[-1], d), np.float16)
    x = np.zeros((b.n, 2 * d), np.float32)
    order = np.argsort(a["ntok"], kind="stable")
    for s in range(0, b.n, bs):
        r = np.sort(order[s:s + bs])
        ob = b.tensors(r, "cpu")
        m(ob)
        nt, no = a["ntok"][r].astype(np.int64), a["nopt"][r].astype(np.int64)
        h = got["h"][:, 1:].numpy()
        tok[np.concatenate([np.arange(b.tok_off[i], b.tok_off[i + 1]) for i in r])] = h[np.arange(h.shape[1])[None] < nt[:, None]]
        opt[np.concatenate([np.arange(b.opt_off[i], b.opt_off[i + 1]) for i in r])] = got["o"][:, :d].numpy()
        assert len(got["o"]) == no.sum()
        x[r] = got["x"].numpy()
    for k in hooks + [hv]:
        k.remove()
    m.clear_cache()
    return tok, opt, x


def prep(args):
    torch.set_num_threads(args.threads)
    m = load_net(args)
    with torch.no_grad():
        m.eval()
        np.save(Path(args.out) / "cards.npy", m.cards()[0].numpy())
    for p in sorted(Path(args.out).glob(f"{args.phase}_*_[0-9]*_*.npz")):
        q = p.with_name("feat_" + p.name)
        if q.exists():
            continue
        a = load_part(p)
        tok, opt, x = features(m, a)
        np.savez(q, tok=tok, opt=opt, x=x)
        print(q.name, flush=True)


# ---------------------------------------------------------------- the helpers

class Helper(nn.Module):
    """A transformer (width 128, 3 layers) over the frozen network's token vectors and, when hidden, the opponent's hand and both
    libraries. V = the network's own value + a correction that starts at zero; u(s, a) = a move score that starts at zero, less its
    average under the network's odds. sh: a second set of move scores for the shuffled check, on the same trunk without moving it."""

    def __init__(self, cards, hidden, n_glo, d=128, layers=3, heads=4, ff=256):
        super().__init__()
        self.hidden = hidden
        self.register_buffer("cards", torch.from_numpy(cards).float(), persistent=False)
        dc = cards.shape[1]
        self.summ = nn.Linear(2 * dc + n_glo + 1, d)
        self.tok, self.card, self.deck = nn.Linear(dc, d), nn.Linear(dc, d), nn.Linear(dc, d)
        self.kind = nn.Embedding(6, d)
        self.pos = nn.Embedding(LIB_NEXT, d)
        self.count = nn.Linear(2, d)
        self.trunk = nn.TransformerEncoder(nn.TransformerEncoderLayer(d, heads, ff, 0.0, "gelu", batch_first=True, norm_first=True),
                                           layers, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(d)
        self.v = nn.Sequential(nn.Linear(d, d), nn.GELU(), nn.Linear(d, 1))
        self.move, self.sh = Moves(dc, d, heads), Moves(dc, d, heads)
        nn.init.zeros_(self.v[2].weight)
        nn.init.zeros_(self.v[2].bias)

    def forward(self, z):
        g = self.summ(torch.cat([z["x"], z["glo"], z["value"][:, None]], -1))
        dn = z["deck_n"]
        dk = self.deck((self.cards[z["deck_i"]] * dn[..., None]).sum(1) / dn.sum(1, keepdim=True).clamp(min=1))
        parts = [g[:, None], dk[:, None], self.tok(z["tok"]) + self.kind.weight[0]]
        mask = [torch.ones(len(g), 2, dtype=torch.bool), z["tmask"]]
        if self.hidden:
            parts.append(self.card(self.cards[z["opp_hand"]]) + self.kind.weight[1])
            mask.append(z["opp_hand"] > 0)
            for k, key in ((2, "own_lib"), (4, "opp_lib")):
                lb = z[key]
                parts.append(self.card(self.cards[lb[:, :LIB_NEXT]]) + self.kind.weight[k] + self.pos.weight)
                mask.append(lb[:, :LIB_NEXT] > 0)
                rest = lb[:, LIB_NEXT:]
                n = (rest > 0).sum(1, keepdim=True).float()
                c = torch.cat([n / 20, (lb > 0).sum(1, keepdim=True) / 20], 1)
                parts.append((self.card(self.cards[rest].sum(1) / n.clamp(min=1)) + self.kind.weight[k + 1] + self.count(c))[:, None])
                mask.append(torch.ones(len(g), 1, dtype=torch.bool))
        h, keep = torch.cat(parts, 1), torch.cat(mask, 1)
        h = self.norm(self.trunk(h, src_key_padding_mask=~keep))
        V = z["value"] + self.v(h[:, 0]).squeeze(-1)
        return V, self.move(h, keep, z), self.sh(h.detach(), keep, z)


class Moves(nn.Module):
    def __init__(self, dc, d, heads):
        super().__init__()
        self.opt = nn.Linear(dc + 1, d)
        self.att = nn.MultiheadAttention(d, heads, batch_first=True)
        self.out = nn.Sequential(nn.Linear(3 * d, d), nn.GELU(), nn.Linear(d, 1))
        nn.init.zeros_(self.out[2].weight)
        nn.init.zeros_(self.out[2].bias)

    def forward(self, h, keep, z):
        q = self.opt(torch.cat([z["opt"], z["logpi"].clamp(min=-12)[..., None] / 4], -1))
        a = self.att(q, h, h, key_padding_mask=~keep, need_weights=False)[0]
        s = self.out(torch.cat([q, a, h[:, :1].expand_as(q)], -1)).squeeze(-1)
        return s - (s * z["pi"]).sum(1, keepdim=True)


def ragged(x, off, rows, n):
    t = torch.arange(int(n.max()))[None] < n[:, None]
    idx = torch.from_numpy(np.concatenate([np.arange(off[i], off[i + 1]) for i in rows]))
    out = torch.zeros(t.shape + x.shape[1:])
    out[t] = torch.from_numpy(x[idx.numpy()]).float()
    return out, t


def pack(args):
    """The fitting rows of every file joined into one .npy per field, so that several fits share them in memory."""
    out = Path(args.out)
    ps = sorted(out.glob("fit_*.npz"))
    (out / "packed").mkdir(exist_ok=True)
    keys = [k for k in np.load(ps[0]).files if k not in ("tok_f", "tok_i", "opt_i", "opt_f")]
    for k in keys:
        np.save(out / "packed" / f"a_{k}.npy", np.concatenate([np.load(p)[k] for p in ps]))
    np.save(out / "packed" / "a_set.npy", np.concatenate([np.full(len(np.load(p)["act"]), SETS.index(p.name.split("_")[1])) for p in ps]))
    for k in ("tok", "opt", "x"):
        np.save(out / "packed" / f"f_{k}.npy", np.concatenate([np.load(p.with_name("feat_" + p.name))[k] for p in ps]))


class Data:
    def __init__(self, paths, packed=None):
        if packed is not None:
            r = lambda pre: {p.stem[2:]: np.load(p, mmap_mode="r") for p in packed.glob(f"{pre}_*.npy")}
            self.a, self.f = r("a"), r("f")
        else:
            self.read(paths)
        self.a["uid"] = self.a["game"] * 2 + self.a["set"]
        self.n = len(self.a["act"])
        self.to = np.r_[0, np.cumsum(self.a["ntok"].astype(np.int64))]
        self.oo = np.r_[0, np.cumsum(self.a["nopt"].astype(np.int64))]

    def read(self, paths):
        ps = [load_part(p) for p in paths]
        fs = [load_part(p.with_name("feat_" + p.name)) for p in paths]
        for i, p in enumerate(ps):       # game numbers restart in every set
            p["set"] = np.full(len(p["act"]), SETS.index(paths[i].name.split("_")[1]))
        skip = {"tok_f", "tok_i", "opt_i", "opt_f"}
        self.a = concat([{k: v for k, v in p.items() if k not in skip} for p in ps])
        self.f = concat(fs)

    def batch(self, r):
        a, t = self.a, lambda k, dt: torch.from_numpy(a[k][r].astype(dt))
        z = {"x": torch.from_numpy(self.f["x"][r]), "glo": t("glo_f", np.float32), "value": t("value", np.float32),
             "deck_i": t("deck_i", np.int64), "deck_n": t("deck_n", np.float32), "opp_hand": t("opp_hand", np.int64),
             "own_lib": t("own_lib", np.int64), "opp_lib": t("opp_lib", np.int64), "act": t("act", np.int64)}
        nh = max(1, int((a["opp_hand"][r] > 0).sum(1).max()))
        z["opp_hand"] = z["opp_hand"][:, :nh]
        z["tok"], z["tmask"] = ragged(self.f["tok"], self.to, r, torch.from_numpy(a["ntok"][r].astype(np.int64)))
        z["opt"], om = ragged(self.f["opt"], self.oo, r, torch.from_numpy(a["nopt"][r].astype(np.int64)))
        lp, _ = ragged(a["tgt"], self.oo, r, torch.from_numpy(a["nopt"][r].astype(np.int64)))
        z["logpi"] = lp
        pi = lp.exp() * om
        z["pi"] = pi / pi.sum(1, keepdim=True)
        return z


def scales(out):
    """The planted payments' sizes: move luck's variance over a game is half of today's unexplained variance, draw luck's equals it.
    Two numbers from the first decisions of the measured games, which keep every row (of the fitting games' 16 random rows, first
    decisions come more often from short games)."""
    v = {k: [] for k in ("R", "value", "mv_ret", "dr_ret")}
    for p in sorted(out.glob("grad_*.npz")):
        with np.load(p) as z:
            f = z["first"]
            for k in v:
                v[k].append(z[k][f])
    v = {k: np.concatenate(x) for k, x in v.items()}
    res = np.var(v["R"] - v["value"])
    return float(np.sqrt(0.5 * res / np.var(v["mv_ret"]))), float(np.sqrt(res / np.var(v["dr_ret"])))


def targets(D, plant, sc):
    a = D.a
    if not plant:
        return a["R"].astype(np.float32), a["adv"].astype(np.float32)
    c1, c2 = sc
    return ((a["R"] + c1 * a["mv_ret"] + c2 * a["dr_ret"]).astype(np.float32), (a["adv"] + c1 * a["mv_adv"] + c2 * a["dr_adv"]).astype(np.float32))


def batches(D, rows, bs, rng=None):
    """Rows of like length together."""
    if rng is None:
        o = rows[np.argsort(D.a["ntok"][rows], kind="stable")]
        return [o[i:i + bs] for i in range(0, len(o), bs)]
    o = rng.permutation(rows)
    out = []
    for i in range(0, len(o), bs * 32):
        out += batches(D, o[i:i + bs * 32], bs)
    return [out[i] for i in rng.permutation(len(out))]


@torch.no_grad()
def apply(net, D, rows):
    net.eval()
    V, U, S = (np.zeros(D.n) for _ in range(3))
    for r in batches(D, rows, 1024):
        z = D.batch(r)
        v, u, s = net(z)
        V[r] = v.numpy()
        U[r] = u.gather(1, z["act"][:, None])[:, 0].numpy()
        S[r] = s.gather(1, z["act"][:, None])[:, 0].numpy()
    return V, U, S


def fit(args):
    torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    out, plant, hidden = Path(args.out), args.net.endswith("_plant"), args.net.startswith("hid")
    cards = np.load(out / "cards.npy")
    D = Data(None, out / "packed")
    sc = scales(out)
    TV, TU = targets(D, plant, sc)
    rng = np.random.default_rng(args.seed)
    val = np.random.default_rng(7).random(10 ** 6)[D.a["uid"] % 10 ** 6] < 0.1
    tr, va = np.nonzero(~val)[0], np.nonzero(val)[0]
    act = D.a["act"].astype(np.int64)
    shuf = (rng.random(D.n) * D.a["nopt"]).astype(np.int64)     # the shuffled check's moves
    net = Helper(cards, hidden, D.a["glo_f"].shape[1])
    if args.start:      # go on from an earlier fit, on new games
        net.load_state_dict(torch.load(Path(args.start) / f"net_{args.net}.pt", weights_only=False)["state"])
    dec = [p for p in net.parameters() if p.ndim > 1]
    opt = torch.optim.AdamW([{"params": dec, "weight_decay": 0.01}, {"params": [p for p in net.parameters() if p.ndim <= 1], "weight_decay": 0.0}], lr=args.lr)
    steps = args.epochs * (len(tr) // args.bs + 1)
    best, state, log, k, t0 = {}, {}, [], 0, time.time()

    def check():
        V, U, S = apply(net, D, va)
        torch.save({n: p for n, p in net.state_dict().items()}, out / f"last_{args.net}.pt")
        m = {"v": float(np.mean((V[va] - TV[va]) ** 2)), "u": float(np.mean((U[va] - TU[va]) ** 2)),
             "v0": float(np.mean((D.a["value"][va] - TV[va]) ** 2)), "u0": float(np.mean(TU[va] ** 2)), "step": k, "s": round(time.time() - t0)}
        log.append(m)
        print(json.dumps({"net": args.net, **m}), flush=True)
        tot = m["v"] + m["u"]
        if tot < best.get("tot", 1e9):
            best["tot"] = tot
            state.update({n: p.clone() for n, p in net.state_dict().items()})
        net.train()

    check()
    every = max(1, steps // (args.epochs * 2))
    for ep in range(args.epochs):
        for r in batches(D, tr, args.bs, rng):
            for gr in opt.param_groups:
                gr["lr"] = args.lr * min(1, (k + 1) / 200) * 0.5 * (1 + np.cos(np.pi * min(1, k / steps)))
            z = D.batch(r)
            with torch.autocast("cpu", torch.bfloat16, enabled=args.bf16):
                V, u, s = net(z)
            V, u, s = V.float(), u.float(), s.float()
            tu = torch.from_numpy(TU[r])
            loss = (F.mse_loss(V, torch.from_numpy(TV[r])) + F.mse_loss(u.gather(1, z["act"][:, None])[:, 0], tu)
                    + F.mse_loss(s.gather(1, torch.from_numpy(shuf[r])[:, None])[:, 0], tu))
            opt.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            k += 1
            if k % every == 0:
                check()
    if log[-1]["step"] != k:
        check()
    torch.save({"state": state, "hidden": hidden, "plant": plant, "scales": sc, "log": log, "rows": len(tr), "wall_s": time.time() - t0},
               out / f"net_{args.net}.pt")


def load_helper(out, name, cards, n_glo):
    ck = torch.load(out / f"net_{name}.pt", weights_only=False)
    h = Helper(cards, ck["hidden"], n_glo)
    h.load_state_dict(ck["state"])
    return h, ck


# ---------------------------------------------------------------- every grade on the measured games

def values(args):
    torch.set_num_threads(args.threads)
    out = Path(args.out)
    cards = np.load(out / "cards.npy")
    rep = {}
    for p in sorted(out.glob("grad_*.npz")):
        D = Data([p])
        a = D.a
        G, S, R = a["game"], a["seat"].astype(int), a["R"]
        A = {}

        def add(name, V, u=None, opp=False, r=None):
            for lam, t in ((LAM, "95"), (1.0, "1"))[r is not None:]:      # the planted check is read at lambda 1
                A[f"{name}_{t}"] = grades(G, S, R, V, u, lam, opp, r)
        rows = np.arange(D.n)
        ev = lambda v, y: float(1 - np.mean((y - v) ** 2) / np.var(y))
        add("base", a["value"])
        h, _ = load_helper(out, "pub", cards, a["glo_f"].shape[1])
        V, u, sh = apply(h, D, rows)
        info = {"ev_net": ev(a["value"], R), "ev_pub": ev(V, R), "u_sd_pub": float(u.std()), "adv_sd": float(a["adv"].std())}
        add("pub", V)
        add("350a", V, u)
        add("350b", V, u, True)
        add("shuf", V, sh, True)
        h, _ = load_helper(out, "hid", cards, a["glo_f"].shape[1])
        V, u, _ = apply(h, D, rows)
        info.update(ev_hid=ev(V, R), u_sd_hid=float(u.std()))
        add("384h", V)
        add("384hb", V, u, True)
        if (out / "net_pub_plant.pt").exists():
            h, ck = load_helper(out, "pub_plant", cards, a["glo_f"].shape[1])
            c1, c2 = ck["scales"]
            r = c1 * a["mv"] + c2 * a["dr"]
            V, u, _ = apply(h, D, rows)
            add("Pbase", a["value"], None, False, r)
            add("Ppub", V, None, False, r)
            add("P350b", V, u, True, r)
            add("Ptrue", V, c1 * a["g"], True, r)       # the true payments as the helper's move terms
            info["plant_u_corr"] = float(np.corrcoef(u, a["g"])[0, 1])
            h, _ = load_helper(out, "hid_plant", cards, a["glo_f"].shape[1])
            V, u, _ = apply(h, D, rows)
            add("P384h", V, None, False, r)
        np.savez(out / f"adv_{p.name}", **A)
        rep[p.name] = {**info, "sd": {k: float(v.std()) for k, v in A.items()}}
        print(p.name, json.dumps({k: round(v, 4) for k, v in info.items()}), flush=True)
    json.dump(rep, open(out / "values.json", "w"), indent=1)


# ---------------------------------------------------------------- gradients

def sketcher(P, m):
    g = torch.Generator().manual_seed(350385)
    h = torch.randint(0, m, (P,), generator=g)
    s = (torch.randint(0, 2, (P,), generator=g) * 2 - 1).float()
    return lambda G: torch.zeros(G.shape[0], m).index_add_(1, h, G * s).numpy()


class OnlyTheseCards:
    """The network with its card encoder run on one game's cards alone: the same gradients, about ten times less card work.
    Row numbers in the batch are swapped for places in the short table."""

    def __init__(self, m):
        assert not m.inputs3 and m.deck is None and m.incoming_target is None     # they read cards from other places
        self.c, self.full, self.ids = m.cards, dict(m.cards._buffers), m.cards.ids

    def use(self, b, rows):
        r = Batch(b.a).select(np.isin(np.arange(b.n), rows)).a
        used = np.unique(np.r_[0, r["tok_i"][:, 0], r["glo_i"][:, 3]])
        t = torch.from_numpy(used.astype(np.int64))
        for k, v in self.full.items():
            self.c._buffers[k] = v[t]
        self.c.__dict__["ids"] = SimpleNamespace(weight=self.ids.weight[t])     # stands in front of the full table
        r["tok_i"], r["glo_i"] = r["tok_i"].copy(), r["glo_i"].copy()
        r["tok_i"][:, 0] = np.searchsorted(used, r["tok_i"][:, 0])
        r["glo_i"][:, 3] = np.searchsorted(used, r["glo_i"][:, 3])
        return Batch(r)

    def restore(self):
        self.c._buffers.update(self.full)
        self.c.__dict__.pop("ids", None)


def game_grads(m, params, b, rows, W, few=None):
    """Gradients of -sum_t A_t log pi(a_t) over one game's rows, one for each column of W [n, C]: the trainer's policy loss with
    the ratio at 1. Returns [C, P]."""
    act = torch.from_numpy(b.a["act"][rows].astype(np.int64))
    W = torch.from_numpy(W.astype(np.float32))
    if few is not None:
        b = few.use(b, rows)
        rows = np.arange(b.n)
    logits, _ = m(b.tensors(rows, "cpu"))
    lp = torch.log_softmax(logits, -1).gather(1, act[:, None])[:, 0]
    out = torch.zeros(W.shape[1], sum(p.numel() for p in params))
    for c in range(W.shape[1]):
        g = torch.autograd.grad(lp, params, -W[:, c], retain_graph=c < W.shape[1] - 1, allow_unused=True)
        o = 0
        for x, p in zip(g, params):
            if x is not None:
                out[c, o:o + p.numel()] = x.reshape(-1)
            o += p.numel()
    if few is not None:
        few.restore()
    return out


def grad(args):
    torch.set_num_threads(args.threads)
    out = Path(args.out)
    m = load_net(args)
    m.train()
    params = [p for p in m.parameters() if p.requires_grad]
    few = OnlyTheseCards(m)
    sk = sketcher(sum(p.numel() for p in params), args.sketch)
    files = sorted(out.glob("grad_*.npz"))
    t0 = time.time()
    for name in SETS:
        games = [(p, g) for p in files if p.name.split("_")[1] == name for g in np.unique(np.load(p)["game"])][args.part::args.parts][args.skip:]
        acc, cur = None, None
        for p, g in games:
            if p != cur:
                b, z = Batch(load_part(p)), load_part(out / f"adv_{p.name}")
                keys = sorted(z)
                A, cur = np.stack([z[k] for k in keys], 1), p
            if acc is None:
                acc = Acc(keys, args.sketch, len(games))
            rows = np.nonzero(b.a["game"] == g)[0]
            G = sum(game_grads(m, params, b, q, A[q], few) for q in np.split(rows, range(args.max_rows, len(rows), args.max_rows)))
            acc.add(G.numpy().astype(np.float64), sk(G))
            if args.limit and acc.n >= args.limit:
                break
        np.savez(out / f"acc_{name}_{args.part}_{args.skip}.npz", comps=np.array(acc.comps), sum=acc.sum @ acc.sum.T, vec=acc.sum.astype(np.float32),
                 gram=acc.gram[:acc.n], sk=acc.sk[:acc.n],
                 games=np.array([f"{p.name}:{g}" for p, g in games[:acc.n]]))
        print(name, acc.n, round(time.time() - t0), flush=True)


def report(args):
    out = Path(args.out)
    rng = np.random.default_rng(350386)
    S = {}
    for name in SETS:
        zs = [np.load(p) for p in sorted(out.glob(f"acc_{name}_*.npz"))]
        comps = [str(c) for c in zs[0]["comps"]]
        gram, sk = np.concatenate([z["gram"] for z in zs]), np.concatenate([z["sk"] for z in zs])
        vec = sum(z["vec"].astype(np.float64) for z in zs)
        n = len(gram)
        ids = np.concatenate([z["games"] for z in zs])
        assert len(set(ids.tolist())) == n, "the same game twice: clear old acc_ files"
        q = np.einsum("nii->ni", gram)
        tv = np.array([trvar(q[:, i], vec[i] @ vec[i], n) for i in range(len(comps))])
        W = boot_weights(n, args.boot, rng)
        bt = np.zeros((args.boot, len(comps)))
        for i in range(len(comps)):
            m2 = ((W.astype(np.float32) @ sk[:, i]).astype(np.float64) ** 2).sum(1)
            bt[:, i] = (W @ q[:, i] - m2 / n) / (n - 1)
        S[name] = (n, tv, bt)
    ix = {c: i for i, c in enumerate(comps)}

    def ratio(a, b, conf):
        r = {}
        for name in (*SETS, "both"):
            tv = S[name][1] if name in S else sum(S[k][1] for k in SETS)
            bt = S[name][2] if name in S else sum(S[k][2] for k in SETS)
            x = bt[:, ix[a]] / bt[:, ix[b]]
            r[name] = [round(float(tv[ix[a]] / tv[ix[b]]), 4)] + [round(float(v), 4) for v in np.percentile(x, [50 - conf / 2, 50 + conf / 2])]
        return r
    R = {"games": {k: S[k][0] for k in S}, "ratios": {}}
    four = ("350a", "350b", "384h", "384hb")
    pairs = [("base", v, 97.5) for v in four] + [("pub", v, 97.5) for v in four] + [("base", "pub", 95), ("pub", "shuf", 95)]
    pairs += [("Pbase", "Ppub", 95), ("Ppub", "P350b", 95), ("Ppub", "Ptrue", 95), ("Ppub", "P384h", 95)]
    for t in ("95", "1"):
        for a, b, conf in pairs:
            if f"{a}_{t}" in ix and f"{b}_{t}" in ix:
                R["ratios"][f"{a}/{b} lam{t}"] = ratio(f"{a}_{t}", f"{b}_{t}", conf)
    print("games", R["games"])
    for k, v in R["ratios"].items():
        print(f"{k:20s}", *(f"{n} {x[0]:.3f} ({x[1]:.3f}-{x[2]:.3f})" for n, x in v.items()))
    q = R["ratios"]
    if "Ppub/P350b lam1" in q:
        tv = sum(S[k][1] for k in SETS)
        share = float((tv[ix["Ppub_1"]] - tv[ix["P350b_1"]]) / (tv[ix["Ppub_1"]] - tv[ix["Ptrue_1"]]))
        R["planted"] = {"share_of_true_gain": share, "350b_low": q["Ppub/P350b lam1"]["both"][1], "384h_low": q["Ppub/P384h lam1"]["both"][1]}
        R["planted"]["pass"] = bool(share >= 0.5 and R["planted"]["350b_low"] > 1.0 and R["planted"]["384h_low"] >= 1.1)
    R["shuffled_ok"] = {t: q[f"pub/shuf lam{t}"]["both"][0] <= 1.02 for t in ("95", "1")}
    tm = json.load(open(out / "times.json"))["relative"] if (out / "times.json").exists() else {}
    R["early_stop"] = bool(all(q[f"base/{v} lam95"]["both"][2] < 1.1 for v in four) and R.get("planted", {}).get("pass", False))
    R["marks"] = {}
    for v in four:
        x, y = q[f"base/{v} lam95"], q[f"base/{v} lam1"]
        k = {"ratio95>=1.2": x["both"][0] >= 1.2, "low95>=1.1": x["both"][1] >= 1.1, "low1>1": y["both"][1] > 1.0,
             "no set under 1": all(x[n][0] >= 1.0 for n in SETS)}
        if v.startswith("384"):
            k["low v pub>1"] = q[f"pub/{v} lam95"]["both"][1] > 1.0
        rel = tm.get("pub" if v.startswith("350") else "hid")
        k["ratio/time>=1.1"] = None if rel is None else x["both"][0] / rel >= 1.1
        R["marks"][v] = {**k, "relative time": rel, "PASS": all(z is True for z in k.values())}
        print(v, R["marks"][v])
    print({k: R[k] for k in ("planted", "shuffled_ok", "early_stop") if k in R})
    json.dump(R, open(out / "report.json", "w"), indent=1)


def times(args):
    """The learner's time with a helper over its time today, on the same rows: today = 2 passes of the policy network; with a
    helper = that + the helper's forecast of every row + one training pass of the helper over a quarter of the rows."""
    torch.set_num_threads(args.threads)
    out = Path(args.out)
    cards = np.load(out / "cards.npy")
    m = load_net(args)
    m.train()
    p = sorted(out.glob("fit_*.npz"))[-1]
    D, b = Data([p]), Batch(load_part(p))
    rows = np.arange(2048)
    parts = batches(D, rows, 256)

    def clock(f):
        x = []
        for _ in range(3):
            t = time.perf_counter()
            f()
            x.append(time.perf_counter() - t)
        return min(x)

    def policy():      # one minibatch: the cards are encoded once, as the trainer does (its default is 2,048 rows)
        full = m.cards()
        c = [x.detach().requires_grad_() for x in full]
        for r in parts:
            lo, v = m(b.tensors(r, "cpu"), cards=c)
            lp = torch.log_softmax(lo, -1).gather(1, torch.from_numpy(b.a["act"][r].astype(np.int64))[:, None])
            (lp.sum() + (v ** 2).sum()).backward()
        torch.autograd.backward(full, [x.grad for x in c])
    T0 = clock(policy)
    R = {"policy_pass_s": T0, "rows": len(rows), "relative": {}}
    for name, hidden in (("pub", False), ("hid", True)):
        h = Helper(cards, hidden, D.a["glo_f"].shape[1])

        def step():
            for r in parts:
                z = D.batch(r)
                V, u, _ = h(z)
                ((V ** 2).mean() + (u ** 2).mean()).backward()
        with torch.no_grad():
            fw = clock(lambda: [h(D.batch(r)) for r in parts])
        tr = clock(step)
        R[name] = {"forecast_s": fw, "train_s": tr}
        R["relative"][name] = (2 * T0 + fw + 0.25 * tr) / (2 * T0)
    json.dump(R, open(out / "times.json", "w"), indent=1)
    print(json.dumps(R))


def main():
    H = os.path.expanduser("~/w")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["collect", "prep", "fit", "values", "grad", "report", "times", "pack"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--decks", default=f"{H}/decks")
    ap.add_argument("--go-net", default=f"{H}/in/avg5_355.orgw")
    ap.add_argument("--net-pt", default=f"{H}/in/avg5_355.pt")
    ap.add_argument("--set", choices=SETS)
    ap.add_argument("--fit-games", type=int, default=10000)
    ap.add_argument("--grad-games", type=int, default=500)
    ap.add_argument("--k-rows", type=int, default=16)
    ap.add_argument("--chunk", type=int, default=500)
    ap.add_argument("--slots", type=int, default=128)
    ap.add_argument("--go-threads", type=int, default=2)
    ap.add_argument("--seed", type=int, default=350001)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--phase", default="fit", choices=["fit", "grad"])
    ap.add_argument("--net", choices=["pub", "hid", "pub_plant", "hid_plant"])
    ap.add_argument("--start", default="", help="folder of an earlier fit to go on from")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--bs", type=int, default=256)
    ap.add_argument("--lr", type=float, default=1e-3)
    ap.add_argument("--bf16", action="store_true", help="16-bit arithmetic while fitting (faster here)")
    ap.add_argument("--part", type=int, default=0)
    ap.add_argument("--parts", type=int, default=1)
    ap.add_argument("--max-rows", type=int, default=160)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--skip", type=int, default=0, help="games of this part already measured")
    ap.add_argument("--sketch", type=int, default=8192)
    ap.add_argument("--boot", type=int, default=2000)
    args = ap.parse_args()
    Path(args.out).mkdir(parents=True, exist_ok=True)
    globals()[args.cmd](args)


if __name__ == "__main__":
    main()
