"""Exp 332 (--few-ops, with --compile): the rest of the learner's small GPU operations. Same training up to rounding.

After exp 300 the chunks' forward and backward are recorded graphs, but on the L4 (exp 325) an update still started about
92,000 operations one by one. Where they came from, and what this module does instead:

  adding each chunk's gradients, one operation a parameter tensor   the graph hands its gradients back and they are added
                                                                     in one grouped operation (torch._foreach_add_)
  clearing the gradients, one a tensor a step                       one buffer holds them all, cleared at once
  gathering and padding a chunk's rows (about 45, and the graph     inside the graph: the update's rows sit in fixed
  then copied every array it was given)                              buffers (Store), and a chunk is sent as its row numbers
  the card encoder, forward and backward, once a step               torch.compile (ordinary mode: its output must outlive
                                                                     the chunks' graphs, which reuse their memory)

Everything --compile refuses is refused here too (compiled_learner.py)."""
import numpy as np
import torch

from compiled_learner import Compiled, _loss_fn, id_consist_args, up

FLAT = {"tok_f": "tok", "tok_i": "tok", "opt_i": "opt", "opt_f": "opt"}
BOARD = {"b_surv": "tok"}   # exp 327 (--board): there only while it is on
HEAD = 5   # numbers sent before a chunk's row numbers: real rows, then the counts the losses are divided by


class Store(torch.nn.Module):
    """One update's rows in buffers that keep their address and size from update to update, which is what lets a recorded
    graph read them in place (as it does the weights) instead of copying them in each time. A buffer that a later update
    outgrows is replaced by a larger one; the graphs are then recorded again."""
    ROOM = 1.25

    def __init__(self):
        super().__init__()
        self.grown = 0

    def fill(self, dd):
        """Moves dd's arrays in; dd then reads them from here, so the rows are on the device once."""
        groups = (("", dd.flat), ("r_", dd.r), ("t_", dd.t), ("o_", {"tok": dd.tok_off, "opt": dd.opt_off}))
        for pre, arrays in groups:
            for k in list(arrays):
                src, name = arrays[k], pre + k
                have = self._buffers.get(name)
                if have is None or len(have) < len(src) or have.dtype != src.dtype or have.shape[1:] != src.shape[1:]:
                    self.grown += have is not None
                    self._buffers.pop(name, None)
                    del have
                    self.register_buffer(name, torch.zeros(up(len(src) * self.ROOM, 1024), *src.shape[1:], dtype=src.dtype,
                                                           device=src.device), persistent=False)
                    have = self._buffers[name]
                have[:len(src)].copy_(src)
                arrays[k] = have[:len(src)]
        # an array this update lacks (say the picked rows' weights) must not be read from an older one
        want = {pre + k for pre, arrays in groups for k in arrays}
        for name in [n for n in self._buffers if n not in want]:
            del self._buffers[name]
        dd.tok_off, dd.opt_off = groups[3][1]["tok"], groups[3][1]["opt"]


def chunk_rows(st, idx, T, W, N):
    """compiled_learner.pad_rows on the device alone: rows idx padded to T tokens, W + 8 option columns, N real options."""
    r = {k[2:]: v.index_select(0, idx) for k, v in st._buffers.items() if k.startswith("r_")}
    out = dict(r)
    for which, width in (("tok", T), ("opt", W + 8)):
        ar = torch.arange(width, device=idx.device)[None]
        m = ar < r["n" + which][:, None]
        at = torch.where(m, st._buffers["o_" + which].index_select(0, idx)[:, None] + ar, 0)
        for k, g in {**FLAT, **BOARD}.items():
            if g == which and k in st._buffers:
                out[k] = (st._buffers[k][at] * m.unsqueeze(-1)).to(torch.int32 if k.endswith("_i") else torch.float32)
    # the real options' (row, column), row by row; the places left over point at (0, W), a column cut off before the loss
    n = r["nopt"].long()
    end = n.cumsum(0)
    j = torch.arange(N, device=idx.device)
    row = torch.searchsorted(end, j, right=True)
    real = row < len(idx)
    row = torch.where(real, row, 0)
    out["opt_bi"] = row
    out["opt_oj"] = torch.where(real, j - (end - n).index_select(0, row), W)
    return out


class Grouped:
    """--few-ops without --compile (the Mac, where compiling a toy step was slower: exp 264): only the gradients are grouped."""
    rows = None     # no fixed chunk size
    params = None
    join = None     # the Mac's GPU has no grouped add: neighbouring gradients are joined and added as one

    def scaled(self, loss):   # Compiled's: --amp needs --compile
        return loss

    def unscale(self, opt):
        pass

    def opt_step(self, opt):
        opt.step()

    def start(self, a, plan_parts):
        self.chunks = 0

    def finish(self):
        return {"compiled": 0, "eager": self.chunks, "few_ops": True}

    def chunk(self, mdl, leaf, part, cx, padded):
        self.chunks += 1

    # --- one minibatch ---

    def begin(self, params):
        """Every gradient is a piece of one buffer."""
        if self.params is None or len(self.params) != len(params) or any(p is not q for p, q in zip(self.params, params)):
            if len({(p.dtype, p.device) for p in params}) != 1:
                raise ValueError("--few-ops: the parameters differ in type or device")
            self.params = list(params)
            self.flat = torch.zeros(sum(p.numel() for p in params), dtype=params[0].dtype, device=params[0].device)
            self.at = np.cumsum([0] + [p.numel() for p in params]).tolist()
            if self.join is None:
                self.join = self.flat.device.type == "mps"
            self.grads = [g.view_as(p) for g, p in zip(self.flat.split([p.numel() for p in params]), params)]
        self.flat.zero_()
        self.reached = [False] * len(params)

    def end(self, params):
        """The optimizer's view of it; a parameter no backward reached has no gradient, as without the switch."""
        for p, g, r in zip(params, self.grads, self.reached):
            p.grad = g if r else None

    def add(self, grads, leaf_sums=(), leaf_grads=()):
        into, new, run = list(leaf_sums), list(leaf_grads), []
        for i, g in enumerate((*grads, None)):
            if g is not None:
                self.reached[i] = True
                if self.join:
                    run.append(g.reshape(-1))
                else:
                    into.append(self.grads[i])
                    new.append(g)
            elif run:   # neighbours in the buffer: joined, then added at once
                n = sum(len(x) for x in run)
                into.append(self.flat[self.at[i] - n:self.at[i]])
                new.append(torch.cat(run))
                run = []
        if into:
            torch._foreach_add_(into, new)

    def parts(self, mdl, cards, parts, cx, ordinary, padded, nstat):
        """train_a4._run_parts for one minibatch: its summed stats, its gradients left in self.grads. ordinary(leaf, part, cx):
        the chunk's loss and stats without the switch, for a chunk that doesn't fit the shapes."""
        cards, n = [*cards, *(cx.get("cards_m") or ())], len(cards)   # --id-consist's second set of card vectors goes the same way
        leaf = [c.detach().requires_grad_(c.requires_grad) for c in cards]
        if len(cards) > n:
            cx = dict(cx, cards_m=tuple(leaf[n:]))
        live = [c for c in leaf if c.requires_grad]
        sums = [torch.zeros_like(c) for c in live]
        got = [False] * len(live)
        sts = torch.zeros(nstat, device=leaf[0].device)
        want = [p for p in self.params if p.requires_grad]
        if len(want) != len(self.params):
            raise ValueError("--few-ops: every parameter must be trained")
        for part in parts:
            out = self.chunk(mdl, leaf[:n], part, cx, padded)
            loss, pst = out if out is not None else ordinary(leaf[:n], part, cx)
            g = torch.autograd.grad(self.scaled(loss), live + want, allow_unused=True)
            here = [i for i in range(len(live)) if g[i] is not None]
            for i in here:
                got[i] = True
            self.add(g[len(live):], [sums[i] for i in here], [g[i] for i in here])
            sts = sts + pst.detach()   # added before the next chunk: its graph reuses this one's memory
            del loss, pst, g, out
        src = [(c, s) for c, s, r in zip([c for c in cards if c.requires_grad], sums, got) if r]
        if src:
            self.add(torch.autograd.grad([c for c, _ in src], want, [s for _, s in src], allow_unused=True))
        return sts


class FewOps(Grouped, Compiled):
    scaled, unscale, opt_step = Compiled.scaled, Compiled.unscale, Compiled.opt_step   # not Grouped's

    def __init__(self, args, nk, mode="reduce-overhead"):
        Compiled.__init__(self, args, nk, mode)
        self.store = Store()
        self.loss = _loss_fn(args.clip, args.vf, args.search_w, nk, getattr(args, "board", 0.0), getattr(args, "ref_beta", 0.0),
                             getattr(args, "id_consist", 0.0), self.amp)
        self.few = torch.compile(self._chunk, mode=mode)
        self.enc, self.enc_of = None, None

    def _chunk(self, mdl, st, card, ab, host, tgt, T, W, N, board=None, **more):
        head, idx = host[:HEAD], host[HEAD:].long()
        ob = chunk_rows(st, idx, T, W, N)
        b = st._buffers
        t = {k: b["t_" + k].index_select(0, idx) for k in ("act", "raw", "srch", "old", "adv", "vt", "kind", "alpha")}
        t["mask"] = (torch.arange(len(idx), device=idx.device) < head[0]).float()
        t["w"] = t["mask"] * b["t_rw"].index_select(0, idx) if "t_rw" in b else t["mask"]
        t["tgt"] = torch.zeros(len(idx), W, device=idx.device) if tgt is None else tgt
        for i, k in enumerate(("n_rows", "cnt_raw", "cnt_s", "ce_den"), 1):
            t[k] = head[i].float()
        if board is None:
            return self.loss(mdl, card, ab, ob, t, **more)
        for k in ("b_ahead", "b_ahead_ok", "b_margin"):
            t[k] = b["t_" + k].index_select(0, idx)
        return self.loss(mdl, card, ab, ob, t, board=board, surv=ob.pop("b_surv").squeeze(-1) - 1, **more)

    # --- one update ---

    def start(self, a, plan_parts):
        Compiled.start(self, a, plan_parts)
        self.filled = None

    def finish(self):
        return {**Compiled.finish(self), "few_ops": True, "grown": self.store.grown}

    def cards(self, model):
        if self.enc_of is not model:
            self.enc, self.enc_of = torch.compile(model.cards.forward), model
        return self.enc()

    # --- one chunk ---

    def chunk(self, mdl, cards, part, cx, padded):
        a, dd = cx["a"], cx["dd"]
        if self.filled is not dd:
            self.store.fill(dd)
            self.filled = dd
        shape = self.fit(a, part) if self.shapes else None
        if shape is None:
            self.n_eager += 1
            return None
        T, N = shape
        R, W, B = self.rows, self.shapes["W"], len(part)
        host = np.full(HEAD + R, part[a["nopt"][part].argmin()], np.int32)   # dummy rows: the fewest options
        host[HEAD:HEAD + B] = part
        den = cx["n_rows"] if getattr(self.args, "search_norm", "searched") == "all" else cx["cnt_s"]
        host[:HEAD] = B, cx["n_rows"], cx["cnt_raw"], cx["cnt_s"], den
        tgt = None
        if cx["srch"][part].any():
            tgt = torch.from_numpy(padded(a, "tgt", cx["batch"].opt_off, host[HEAD:].astype(np.int64), W)).to(dd.dev)
        board = cx.get("board")
        more = {**({"board": board} if board is not None else {}), **id_consist_args(cx)}
        if cx.get("ref") is not None:
            more.update(ref=cx["ref"], rcard=cx["ref_cards"][0], rab=cx["ref_cards"][1])
        torch.compiler.cudagraph_mark_step_begin()
        out = self.few(mdl, self.store, cards[0], cards[1], torch.from_numpy(host).to(dd.dev, non_blocking=True), tgt, T, W, N,
                       **more)
        if board is not None:
            board.keep(out[2])
            out = out[:2]
        self.n_compiled += 1
        return out
