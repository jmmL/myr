#!/usr/bin/env python3
"""Exp 332: how many operations the learner starts one by one in a step, by the part of the step, for --compile without and
with --few-ops. Made-up rows on a CPU: it counts PyTorch operations that would each be one or more GPU jobs (views and
bookkeeping left out; a recorded graph counts as none). No times: a CPU can't tell.

  python organic/count_ops_332.py [--rows 6000]
"""
import argparse
import collections
import json
import sys
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import learner_opts  # noqa: E402
import train_a4  # noqa: E402
import verify_273 as v  # noqa: E402
from rollout import Batch  # noqa: E402

FREE = {"view", "reshape", "expand", "transpose", "permute", "select", "slice", "unsqueeze", "squeeze", "detach", "detach_",
        "as_strided", "empty", "empty_like", "empty_strided", "unbind", "split", "split_with_sizes", "alias", "_unsafe_view",
        "result_type", "item", "_local_scalar_dense", "is_nonzero", "to", "resize_", "set_", "t", "_reshape_alias", "flatten",
        "expand_as", "view_as", "lift_fresh", "chunk", "narrow", "unflatten", "numpy_T", "resolve_conj", "resolve_neg",
        "zeros", "zeros_like", "ones", "ones_like", "full", "full_like", "new_zeros", "new_empty", "_has_compatible_shallow_copy_type", "scalar_tensor", "contiguous"}


def count(prof):
    """Innermost aten operations that do work, by name; those inside a compiled graph are left out."""
    n = collections.Counter()

    def walk(e, inside):
        inside = inside or "Compiled" in e.name or "Torch-Compiled" in e.name
        name = e.name[6:] if e.name.startswith("aten::") else None
        # one grouped operation on a GPU (a CPU runs it tensor by tensor)
        kids = [] if name and name.startswith(("_foreach_", "_fused_")) else e.cpu_children
        below = sum(walk(c, inside) for c in kids)
        if name and not below and name not in FREE and not inside:
            n[name] += 1
            return 1
        return below
    for e in prof.events():
        if e.cpu_parent is None:
            walk(e, False)
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=1000, help="rows a step")
    args = ap.parse_args()
    sets = []
    for steps in (2, 4):   # the difference is two steps' worth, free of what the test itself does around them
        a, res = v.toy_rows(args.rows * steps)
        a["rec"][:] = 2
        sets.append((Batch(a), *train_a4.gae(a, res, 0.95)))
    model = v.model_and_opt(None)[0]
    learner_opts.patch_sdpa()
    plain = torch.nn.functional.embedding
    for name, few in (("compile", False), ("compile + few-ops", True)):
        torch.nn.functional.embedding = plain   # each as its arm of run_332.py: both with --embed-select
        learner_opts.patch_embed_select(padding=few)
        x = v.ns(minibatch=args.rows, len_chunks=8, vf=1.0, epochs=1, chunk_backward=True, data_device=True, compile=1,
                 few_ops=few)
        train_a4._COMPILED.clear()
        got = []
        for data in (sets[1], *sets):   # the first compiles
            with torch.profiler.profile(activities=[torch.profiler.ProfilerActivity.CPU]) as prof:
                st = v.run(model, None, *data, x, "cpu", fused=True)[2]
            assert not st["compile"]["eager"], st["compile"]
            got.append(count(prof))
        n = {k: (got[2][k] - got[1][k]) / 2 for k in got[2]}
        print(name, json.dumps({"a_step": round(sum(n.values())), "chunks_a_step": 8, "top": dict(
            sorted(((k, c) for k, c in n.items() if c), key=lambda kc: -kc[1])[:16])}), flush=True)


if __name__ == "__main__":
    main()
