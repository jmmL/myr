"""Exp 300 (--compile): the learner's per-chunk forward, loss and backward through torch.compile(mode="reduce-overhead")
(CUDA graphs), so the CPU issues one recorded graph a chunk instead of thousands of small operations. Same training.

A recorded graph needs fixed shapes, so every chunk is padded to
  rows     R = minibatch / len_chunks, rounded up (with --pick-rows: the expected chunk plus 8%); dummy rows repeat
           the chunk's row with the fewest options and have weight 0
  tokens   one of a few row lengths
           (--pad-step S, exp 369: one for every multiple of S that a chunk needs, so less of the work is padding)
  options  W columns, and N real options (dummy ones point at a column that is cut off before the loss)
The shapes are chosen from the first update's rows. A chunk that doesn't fit runs the ordinary way (train_a4._part_loss,
counted); if more than RESHAPE of an update's chunks did, the shapes are chosen again on the next one. Everything else
(card encoder, optimizer, row choice and weights of --pick-rows) is as without the switch.

Plain PPO and search targets, --board (exp 327) and the pull toward a frozen copy (--ref-beta) and the second
reading with per-card vectors left out (--id-consist, --id-anchor), all inside the recorded graph. No auxiliary outputs, look or packed rows.

--amp (exp 369): the network inside a chunk runs in 16-bit numbers; the card encoder, the losses, the weights and the optimizer stay in
32-bit. bfloat16 is for cards that have it (L4, A100). float16 is for the T4: its small gradients would round to 0, so every loss of a
step is multiplied by a scale that is divided out before the gradients are clipped, and a step whose gradients overflow is left out
and the scale halved (PyTorch's GradScaler)."""
import numpy as np
import torch

RESHAPE, MAX_RESHAPES = 0.05, 3


def up(x, m):
    return -(-int(x) // m) * m


class Compiled:
    def __init__(self, args, nk, mode="reduce-overhead"):
        self.args, self.nk = args, nk
        pick = float(getattr(args, "pick_rows", 0) or 0)
        if pick:   # picked rows come out near minibatch * share: size the chunk for them, not for the whole minibatch
            n = max(1, round(args.len_chunks * pick))
            self.rows = up(1.08 * args.minibatch * pick / n, 8)
        else:
            self.rows = up(-(-args.minibatch // args.len_chunks), 8)
        self.shapes = None
        self.reshapes = 0
        self.step = int(getattr(args, "pad_step", 0) or 0)
        amp = getattr(args, "amp", "none")
        self.amp = None if amp == "none" else getattr(torch, amp)
        dev = str(getattr(args, "train_device", "cpu")).split(":")[0]
        self.scaler = torch.amp.GradScaler(dev) if amp == "float16" else None
        cfg = torch._dynamo.config
        cfg.recompile_limit = max(getattr(cfg, "recompile_limit", 0), 256)
        cfg.automatic_dynamic_shapes = False
        cfg.assume_static_by_default = True
        self.fn = torch.compile(_loss_fn(args.clip, args.vf, args.search_w, nk, getattr(args, "board", 0.0),
                                         getattr(args, "ref_beta", 0.0),
                                         getattr(args, "id_consist", 0.0), self.amp), mode=mode)
        self.zero, self.got, self.hooks, self.hooked = {}, set(), [], None
        self.reset_counts()

    # --- one update ---

    def reset_counts(self):
        self.n_compiled, self.n_eager = 0, 0
        self.graphs0 = self._graphs()

    @staticmethod
    def _graphs():
        return int(torch._dynamo.utils.counters["stats"]["unique_graphs"])

    def start(self, a, plan_parts):
        """Before an update; plan_parts: the first epoch's chunks (row numbers), used when shapes must be chosen."""
        self.reset_counts()
        if self.shapes is None:
            self.shapes = choose_shapes(a["ntok"], a["nopt"], plan_parts, self.rows, self.step)

    def finish(self):
        """After an update: what ran how, and whether the next one should choose its shapes again."""
        total = self.n_compiled + self.n_eager
        out = {"compiled": self.n_compiled, "eager": self.n_eager, "graphs": self._graphs() - self.graphs0,
               "rows": self.rows, "lengths": self.shapes["T"], "columns": self.shapes["W"]}
        if total and self.n_eager / total > RESHAPE and self.reshapes < MAX_RESHAPES:
            self.shapes, self.reshapes = None, self.reshapes + 1
        if self.amp is not None:
            out["amp"] = str(self.amp).split(".")[1]
        if self.scaler is not None:
            out["loss_scale"] = self.scaler.get_scale()   # half of the last update's: a step was left out
            if out["loss_scale"] < 1:   # 17 steps left out since the start: something isn't finite at any scale, and nothing would be learned
                raise FloatingPointError(f"16-bit: the loss scale fell to {out['loss_scale']}; train without --amp float16")
        return out

    # --- 16-bit's loss scale; without it nothing is added ---

    def scaled(self, loss):
        return loss if self.scaler is None else self.scaler.scale(loss)

    def unscale(self, opt):
        """Before the gradients are clipped."""
        if self.scaler is not None:
            self.scaler.unscale_(opt)

    def opt_step(self, opt):
        if self.scaler is None:
            opt.step()
        else:
            self.scaler.step(opt)
            self.scaler.update()

    # --- one minibatch ---

    def begin(self, params):
        """Gradients that exist before the recorded backward adds into them: a gradient first created by it could be the
        graph's own buffer, which the next chunk overwrites."""
        if self.hooked is None or len(self.hooked) != len(params) or any(p is not q for p, q in zip(self.hooked, params)):
            for h in self.hooks:
                h.remove()
            self.hooks = [p.register_post_accumulate_grad_hook(self.got.add) for p in params if p.requires_grad]
            self.hooked = list(params)
        for p in params:
            if p.requires_grad:
                p.grad = torch.zeros_like(p)
        self.got.clear()

    def end(self, params):
        """A parameter no backward reached has no gradient, as without the switch (Adam then leaves it alone)."""
        for p in params:
            if p not in self.got:
                p.grad = None

    def leaves(self, leaf):
        for c in leaf:
            if c.requires_grad:
                c.grad = torch.zeros_like(c)

    # --- one chunk ---

    def fit(self, a, part):
        """(row length, real options) of the fixed shape that holds part, or None."""
        s, B = self.shapes, len(part)
        if B > self.rows:
            return None
        ntok, nopt = a["ntok"][part], a["nopt"][part]
        t = int(ntok.max())
        n = int(nopt.sum()) + (self.rows - B) * int(nopt.min())
        for T in s["T"]:
            if t <= T:
                if n <= s["N"][T] and int(nopt.max()) <= s["W"]:
                    return T, s["N"][T]
                if not self.step:
                    return None   # with --pad-step the next length may have the room: many lengths, each seen in few chunks
        return None

    def chunk(self, mdl, cards, part, cx, padded):
        """(loss, stats) of one chunk through the recorded graph, or None: run it the ordinary way."""
        a, dd = cx["a"], cx["dd"]
        shape = self.fit(a, part) if self.shapes else None
        if shape is None:
            self.n_eager += 1
            return None
        T, N = shape
        R, W, B = self.rows, self.shapes["W"], len(part)
        fewest = part[a["nopt"][part].argmin()]   # dummy rows cost as few options as possible
        full = np.concatenate([part, np.full(R - B, fewest, part.dtype)])
        ob, idx = pad_rows(dd, full, T, W, N)
        dev = dd.dev
        t = {k: dd.row(k, idx) for k in ("act", "raw", "srch", "old", "adv", "vt", "kind", "alpha")}
        t["mask"] = (torch.arange(R, device=dev) < B).float()
        t["w"] = t["mask"] * dd.row("rw", idx) if "rw" in dd.t else t["mask"]
        if cx["srch"][part].any():
            t["tgt"] = torch.from_numpy(padded(a, "tgt", cx["batch"].opt_off, full, W)).to(dev)
        else:
            if (R, W) not in self.zero:
                self.zero[R, W] = torch.zeros(R, W, device=dev)
            t["tgt"] = self.zero[R, W]
        den = cx["n_rows"] if getattr(self.args, "search_norm", "searched") == "all" else cx["cnt_s"]
        for k, v in (("n_rows", cx["n_rows"]), ("cnt_raw", cx["cnt_raw"]), ("cnt_s", cx["cnt_s"]), ("ce_den", den)):
            t[k] = torch.full((), float(v), device=dev)
        board = cx.get("board")
        more = {}
        more.update(id_consist_args(cx))
        if cx.get("ref") is not None:
            more.update(ref=cx["ref"], rcard=cx["ref_cards"][0], rab=cx["ref_cards"][1])
        if board is not None:   # exp 327
            for k in ("b_ahead", "b_ahead_ok", "b_margin"):
                t[k] = dd.row(k, idx)
            surv = dd._pad(dd.tok_off, dd.r["ntok"].index_select(0, idx), T, idx, ("b_surv",), (torch.float32,))[0]
            more.update(board=board, surv=surv.squeeze(-1) - 1)
        torch.compiler.cudagraph_mark_step_begin()
        loss, st, *extra = self.fn(mdl, cards[0], cards[1], ob, t, **more)
        if extra:
            board.keep(extra[0])
        self.n_compiled += 1
        return loss, st


def id_consist_args(cx):
    """--id-consist's inputs to the recorded graph: this minibatch's card vectors with some left out, and the frozen anchor."""
    if cx.get("cards_m") is None:
        return {}
    m, anchor = cx["cards_m"], cx.get("anchor")
    more = {"mcard": m[0], "mab": m[1]}
    return more if anchor is None else {**more, "anchor": anchor, "acard": anchor._cards[0], "aab": anchor._cards[1]}


def choose_shapes(ntok, nopt, parts, rows, step=0):
    """Fixed shapes that hold these chunks, with room to spare: up to four row lengths, W columns, N real options.
    step (--pad-step): a row length for every multiple of step that one of these chunks needs, and one longer."""
    dims = []
    for p in parts:
        no = nopt[p]
        dims.append((up(ntok[p].max(), step or 16), up(no.max(), 8), int(no.sum()) + max(0, rows - len(p)) * int(no.min())))
    ts = np.array([d[0] for d in dims])
    if step:
        T = sorted({int(t) for t in ts} | {int(ts.max()) + step})
    else:
        T = sorted({int(t) for t in np.quantile(ts, [0.25, 0.5, 0.75], method="higher")} | {int(ts.max()) + 16})
    most = max(d[2] for d in dims)
    N = {}
    for t, _, n in dims:
        b = next(x for x in T if x >= t)
        N[b] = max(N.get(b, 0), n)
    N = {t: up(N.get(t, most) * 1.25, 256) for t in T}
    return {"T": T, "W": max(d[1] for d in dims) + 8, "N": N}


def pad_rows(dd, full, T, W, N):
    """DeviceRows.ob's values for rows `full`, padded to T tokens, W + 8 option columns and N real options."""
    idx = dd.rows(full)
    nt, no = dd.ntok_h[full], dd.nopt_h[full]
    if len(dd.ar) < max(T, W + 8):
        dd.ar = torch.arange(max(T, W + 8), device=dd.dev)
    r = {k: v.index_select(0, idx) for k, v in dd.r.items()}
    tf, ti = dd._pad(dd.tok_off, r["ntok"], T, idx, ("tok_f", "tok_i"), (torch.float32, torch.int32))
    oi, of = dd._pad(dd.opt_off, r["nopt"], W + 8, idx, ("opt_i", "opt_f"), (torch.int32, torch.float32))
    n = int(no.sum())
    bi = np.zeros(N, np.int64)
    oj = np.full(N, W, np.int64)
    bi[:n] = np.repeat(np.arange(len(full), dtype=np.int64), no)
    oj[:n] = np.arange(n) - np.repeat(np.cumsum(no) - no, no)
    pos = torch.from_numpy(np.stack([bi, oj])).to(dd.dev, non_blocking=True)
    return {"tok_f": tf, "tok_i": ti, "opt_i": oi, "opt_f": of, "opt_bi": pos[0], "opt_oj": pos[1], **r}, idx


def _loss_fn(clip, vf, search_w, nk, board_w=0.0, ref_w=0.0, id_w=0.0, amp=None):
    """train_a4._part_loss for plain PPO and search targets, with no branch on the data; rows count by t["w"]."""
    def loss_fn(mdl, card, ab, ob, t, board=None, surv=None, ref=None, rcard=None, rab=None,
                mcard=None, mab=None, anchor=None, acard=None, aab=None):
        if amp is None:
            logits, value = mdl(ob, cards=(card, ab))
        else:
            with torch.autocast(device_type=card.device.type, dtype=amp):
                logits, value = mdl(ob, cards=(card, ab))
            logits, value = logits.float(), value.float()
        logits = logits[:, :t["tgt"].shape[1]]
        valid = torch.isfinite(logits)
        logp = torch.log_softmax(logits, -1).masked_fill(~valid, 0)
        p = logp.exp() * valid
        lp = logp.gather(1, t["act"][:, None]).squeeze(1)
        mask, w, mraw = t["mask"], t["w"], t["raw"]
        ratio = torch.exp(lp - t["old"])
        A = t["adv"]
        pi = -torch.min(ratio * A, ratio.clamp(1 - clip, 1 + clip) * A) * w
        pi_sum = (pi * mraw).sum()
        loss = pi_sum / t["cnt_raw"]
        tg = t["tgt"]
        keep = (tg < 0) & valid
        pd = p.detach()
        mass = 1 - (pd * keep).sum(1, keepdim=True)
        target = torch.where(keep, pd, tg.clamp(min=0) * mass)
        ce_sum = (-(target * logp).sum(1) * t["srch"] * mask).sum()
        loss = loss + search_w * ce_sum / t["ce_den"]
        v_sum = (((value - t["vt"]) ** 2) * w).sum()
        ent = -(p * logp).sum(1)
        ent_w = ent * w
        loss = loss + (vf * v_sum - (t["alpha"] * ent_w).sum()) / t["n_rows"]
        rk = None
        if ref is not None:   # --ref-beta, as in _part_loss
            with torch.no_grad():
                rl = ref(ob, cards=(rcard, rab))[0][:, :t["tgt"].shape[1]]
                rlogp = torch.log_softmax(rl, -1).masked_fill(~valid, 0)
            rk = ((p * (logp - rlogp)).sum(1) * w).sum() / t["n_rows"]
            loss = loss + ref_w * rk
        ik = iv = None
        if mcard is not None:   # --id-consist: the second reading, some per-card vectors left out
            lm, vm = mdl(ob, cards=(mcard, mab))
            logpm = torch.log_softmax(lm[:, :t["tgt"].shape[1]].float(), -1).masked_fill(~valid, 0)
            if anchor is None:
                tp, tlogp, tv = p.detach(), logp.detach(), value.detach()
            else:
                with torch.no_grad():
                    la, tv = anchor(ob, cards=(acard, aab))
                    tlogp = torch.log_softmax(la[:, :t["tgt"].shape[1]].float(), -1).masked_fill(~valid, 0)
                    tp = tlogp.exp() * valid
            ik = ((tp * (tlogp - logpm)).sum(1) * w).sum() / t["n_rows"]
            iv = (((vm - tv) ** 2) * w).sum() / t["n_rows"]
            loss = loss + id_w * (ik + iv)
        with torch.no_grad():
            one = mraw * w
            cl = (ratio - 1).abs() > clip
            zero = loss.new_zeros(())
            ent_sum = ent_w.sum() / t["n_rows"]
            st = torch.stack([((t["old"] - lp) * one).sum(), pi_sum / t["cnt_raw"], ce_sum / t["cnt_s"],
                              v_sum / t["n_rows"], ent_sum, zero if rk is None else rk, zero, zero, (cl * one).sum() / t["cnt_raw"],
                              zero, zero if ik is None else ik, zero if iv is None else iv, ent_sum]).float()
            st = torch.cat([st, st.new_zeros(nk).index_add(0, t["kind"], ent_w.detach().float())])
        if board is None:
            return loss, st
        more, numbers = board.graph_losses(surv, t, board_w)   # exp 327: reads what mdl's hooks just kept
        return loss + more, st, numbers
    return loss_fn
