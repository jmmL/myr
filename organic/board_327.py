"""Exp 327: training-only outputs that predict how the board turns out (train_a4.py --board W; off by default).

For every decision the trainer already stores what both seats could see, so what happened next is read off the later
rows of the same game. Three things are predicted from the network's own reading of the position:

  survive  each creature on the battlefield, either side: is it still there, under the same controller, when the turn
           after next begins? (both players have then finished the current turn and the next one)
  ahead    at that same moment: my life, the opponent's life, my creatures' total power, the opponent's
  margin   the winner's life at the end of the game, minus for a loss (the last life total any row shows)

Rows carry no object numbers, so a creature is followed by card and controller: with n copies on a side now and m
later, each has min(1, m / n) as its target. Face-down permanents and permanents outside the card pool have no target.
A game that ends before that moment gives no survive / ahead target for its last rows; margin covers them.

The targets are used in the loss only. They are never part of a Batch's observation tensors, of the network's inputs, or
of an export: BoardHeads is a separate module that hangs on two hooks and is dropped with the run. With detach (the
control) the outputs learn from a copy of the network's reading and send nothing back into the network.
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

AHEAD = 2                 # turns: the first row of turn >= now + AHEAD is "later" (turns count each player's)
ZB = 2                    # tok_i[:, 1] of a battlefield permanent (encode.go ZBattlefield)
LIFE, POWER = 20.0, 10.0  # units of the regression targets
CLIP = 2.0                # life beyond 40, power beyond 20
W_SURVIVE, W_AHEAD, W_MARGIN = 0.5, 0.5, 0.1   # with --board 1 their pull on the network is about the value loss's (report, 2)
NONE = -1.0               # a token without a survive target


def turn_of(a):
    return np.rint(a["glo_f"][:, 0].astype(np.float64) * 20).astype(np.int64)


def later_row(a):
    """For each row the first row, of either seat, of the same game at turn >= its own + AHEAD; -1 if there is none.
    Rows of one game are stored in play order (Collector), whatever other games' rows lie between."""
    game = a["game"].astype(np.int64)
    turn = turn_of(a)
    if len(turn) and (turn.min() < 0 or turn.max() + AHEAD >= 1 << 12):
        raise ValueError("board: a turn number out of range")
    _, g = np.unique(game, return_inverse=True)
    key = (g.astype(np.int64) << 12) + turn
    order = np.argsort(key, kind="stable")
    ks = key[order]
    at = np.searchsorted(ks, key + AHEAD, side="left")
    out = np.full(len(key), -1, np.int64)
    ok = at < len(ks)
    ok[ok] = (ks[at[ok]] >> 12) == g[ok]
    out[ok] = order[at[ok]]
    return out


def last_life(a):
    """Life of seats 0 and 1 at each game's last stored row: (game ids sorted, [games, 2])."""
    ids, g = np.unique(a["game"], return_inverse=True)
    last = np.zeros(len(ids), np.int64)
    np.maximum.at(last, g, np.arange(len(g)))
    seat = a["seat"][last].astype(np.int64)
    mine, opp = a["glo_f"][last, 13] * LIFE, a["glo_f"][last, 14] * LIFE
    return ids, np.stack([np.where(seat == 0, mine, opp), np.where(seat == 0, opp, mine)], 1)


def targets(a, results, natural=1):
    """The update's targets (numpy): surv [tokens] in [0, 1] or NONE; ahead [rows, 4]; ahead_ok [rows]; margin [rows]."""
    n = len(a["game"])
    ntok = a["ntok"].astype(np.int64)
    off = np.concatenate([[0], np.cumsum(ntok)])
    seat = a["seat"].astype(np.int64)
    later = later_row(a)
    ok = later >= 0

    ti = a["tok_i"]
    bf = np.nonzero(ti[:, 1] == ZB)[0]                               # battlefield permanents of every row
    row = np.repeat(np.arange(n), ntok)[bf]
    card = ti[bf, 0].astype(np.int64)
    side = ti[bf, 2].astype(np.int64) ^ seat[row]                    # the seat that controls it, whoever looks
    tf = a["tok_f"]
    creature = tf[bf, 20] > 0                                        # toughness is 0 on anything else
    known = (card > 0) & (tf[bf, 16] == 0)

    # copies of a card on a side, now and later: rows used as "later" are few (one a turn), so both are counted at once
    W = int(card.max(initial=0)) + 1
    key = (row * 2 + side) * W + card
    uk, inv, cnt = np.unique(key[known], return_inverse=True, return_counts=True)
    ask = np.nonzero(known & creature & ok[row])[0]
    now = np.zeros(len(bf), np.int64)
    now[known] = cnt[inv]
    want = (later[row[ask]] * 2 + side[ask]) * W + card[ask]
    at = np.searchsorted(uk, want)
    hit = at < len(uk)
    hit[hit] = uk[at[hit]] == want[hit]
    m = np.zeros(len(ask))
    m[hit] = cnt[at[hit]]
    surv = np.full(len(ti), NONE, np.float32)
    surv[bf[ask]] = np.minimum(1.0, m / now[ask])

    power = np.zeros((n, 2))
    np.add.at(power, (row[creature], side[creature]), np.maximum(tf[bf[creature], 19].astype(np.float64) * 5, 0))
    life = np.zeros((n, 2))
    r = np.arange(n)
    life[r, seat], life[r, 1 - seat] = a["glo_f"][:, 13] * LIFE, a["glo_f"][:, 14] * LIFE
    ahead = np.zeros((n, 4), np.float32)
    L, s = later[ok], seat[ok]
    ahead[ok] = np.stack([life[L, s] / LIFE, life[L, 1 - s] / LIFE, power[L, s] / POWER, power[L, 1 - s] / POWER], 1)

    ids, ll = last_life(a)
    win = np.array([results[int(g)][0] if results[int(g)][1] == natural else -1 for g in ids], np.int64)
    g = np.searchsorted(ids, a["game"])
    w = win[g]
    lw = np.where(w >= 0, ll[g, np.maximum(w, 0)], 0.0) / LIFE
    margin = np.where(w < 0, 0.0, np.where(w == seat, lw, -lw))
    return {"surv": surv, "ahead": np.clip(ahead, -CLIP, CLIP), "ahead_ok": ok.astype(np.float32),
            "margin": np.clip(margin, -CLIP, CLIP).astype(np.float32)}


class BoardHeads(nn.Module):
    """The outputs, their optimizer and one update's targets. They read what the network's own outputs read: each
    token's final vector (survive) and the value head's input (ahead, margin), taken by hooks while the network trains.
    Their optimizer and gradient clip are their own, so with detach the network's training is bit for bit the one
    without them (test_board_327.py)."""

    def __init__(self, model, detach: bool, lr: float, seed: int = 327):
        super().__init__()
        d = model.cfg.d
        self.detach = bool(detach)
        self._x, self._host, self._t, self._stats = {}, None, None, []
        with torch.random.fork_rng(devices=[]):    # the run's own random numbers stay where they were
            torch.manual_seed(seed)
            self.survive = nn.Sequential(nn.Linear(3 * d, d), nn.GELU(), nn.Linear(d, 1))
            self.whole = nn.Sequential(nn.Linear(2 * d, 2 * d), nn.GELU(), nn.Linear(2 * d, 5))
        self.lr, self.opt = lr, None
        model.out_norm.register_forward_hook(self._see("tok", True))
        model.value[0].register_forward_pre_hook(self._see("sum", False))

    def to(self, dev):
        super().to(dev)
        self.opt = torch.optim.Adam(self.parameters(), lr=self.lr, eps=1e-5)
        return self

    def _see(self, name, out):
        def hook(m, inp, res=None):
            if m.training:                         # acting and evaluation keep nothing
                self._x[name] = res if out else inp[0]
        return hook

    # -- one update
    def take(self, a, results):
        """This update's targets, from its finished games."""
        self._host = targets(a, results)

    def upload(self, dd, dev):
        h, self._host = self._host, None
        if h is None or len(h["surv"]) != int(dd.ntok_h.sum()):
            raise ValueError("board: no targets for these rows")
        self._t = {k: torch.from_numpy(h[k]).to(dev) for k in ("ahead", "ahead_ok", "margin")}
        dd.t.update({"b_" + k: v for k, v in self._t.items()})   # where --few-ops' recorded graph reads them
        # stored one up, so the padding (0) reads as "no target"
        dd.flat["b_surv"] = torch.from_numpy(h["surv"][:, None] + 1).to(dev)
        self._stats = []

    def chunk_loss(self, dd, part, idx, n_rows):
        T = self._x["tok"].shape[1] - 1
        surv = dd._pad(dd.tok_off, dd.r["ntok"].index_select(0, idx), T, idx, ("b_surv",), (torch.float32,))[0]
        s, ah, mg = self.loss_sums(idx, surv.squeeze(-1) - 1, n_rows)
        self._stats.append(torch.stack([s.detach(), ah.detach(), mg.detach(), s.new_tensor(len(part) / n_rows)]))
        return self.total(s, ah, mg)

    @staticmethod
    def total(s, ah, mg):
        return W_SURVIVE * s + W_AHEAD * ah + W_MARGIN * mg

    def loss_sums(self, idx, surv, n_rows):
        """The chunk's three losses, each over the minibatch's row count, so that chunks add up to the minibatch's.
        surv [B, T]: the survive targets, laid out like the chunk's tokens."""
        t = {k: v.index_select(0, idx) for k, v in self._t.items()}
        return self.losses(surv, t["ahead"], t["ahead_ok"], t["margin"], n_rows)

    def losses(self, surv, ahead, ahead_ok, margin, n_rows, rows=None):
        """loss_sums on the chunk's own targets, with no branch on the data, so it can sit inside a recorded graph
        (compiled_learner.py). rows [B]: 1 for a real row, 0 for a row that only fills the graph's shape; None: all real."""
        h, x = self._x.pop("tok"), self._x.pop("sum")
        if self.detach:
            h, x = h.detach(), x.detach()
        if rows is None:
            rows = surv.new_ones(surv.shape[0])
        mask = (surv >= 0).float()
        z = self.survive(torch.cat([h[:, 1:], x[:, None].expand(-1, h.shape[1] - 1, -1)], -1)).squeeze(-1).float()
        per = F.binary_cross_entropy_with_logits(z, surv.clamp(min=0), reduction="none") * mask
        # every decision counts the same, however many creatures there are: the mean over its creatures
        s = (per.sum(1) / mask.sum(1).clamp(min=1) * rows).sum() / n_rows
        p = self.whole(x).float()
        ah = (((p[:, :4] - ahead) ** 2).mean(1) * ahead_ok * rows).sum() / n_rows
        mg = (((p[:, 4] - margin) ** 2) * rows).sum() / n_rows
        return s, ah, mg

    def graph_losses(self, surv, t, weight):
        """One recorded chunk's part of --board: (what to add to the loss, the numbers finish() averages). t: the chunk's
        row tensors by name; weight: args.board."""
        s, ah, mg = self.losses(surv, t["b_ahead"], t["b_ahead_ok"], t["b_margin"], t["n_rows"], t["mask"])
        stats = torch.stack([s.detach(), ah.detach(), mg.detach(), (t["mask"].sum() / t["n_rows"]).detach()])
        return weight * self.total(s, ah, mg), stats

    def keep(self, stats):
        """A recorded chunk's numbers, copied out: the graph's next call writes over them."""
        self._stats.append(stats.detach().clone())

    def set_lr(self, lr):
        self.lr = lr
        for g in self.opt.param_groups:
            g["lr"] = lr

    def step(self, clip):
        torch.nn.utils.clip_grad_norm_(self.parameters(), clip)
        self.opt.step()

    def finish(self):
        """The update's mean losses for the log (one read of the device)."""
        x = torch.stack(self._stats).sum(0).cpu().numpy()
        self._stats, self._t = [], None
        return {k: round(float(v / x[3]), 5) for k, v in zip(("survive", "ahead", "margin"), x)}

    # -- saves
    def saved(self):
        return {"state": self.state_dict(), "opt": self.opt.state_dict()}

    def load(self, sv):
        self.load_state_dict(sv["state"])
        self.opt.load_state_dict(sv["opt"])
