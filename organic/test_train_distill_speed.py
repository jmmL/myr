"""Exp 183 trainer speed-up: the device-resident data path gives the same model input, targets, loss, gradients and
statistics as the original host path, padded chunks (zero-weight rows) change nothing, and bf16 agrees with float32.

  MTG_SMOKE=1 MTG_SMOKE_GB=3 draft-zero/.venv/bin/python organic/test_train_distill_speed.py [--device mps|cpu]
Small: two shards, a few chunks.
"""
import argparse
import glob
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import train_distill as td  # noqa: E402
from model import load as load_model  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("--device", default="cpu")
a = ap.parse_args()
dev = a.device
shards = sorted(glob.glob(str(ROOT / "organic/runs/085-searchgen/kaggle/searchgen-1/**/shard_*.npz"), recursive=True))[:2]
if not shards:
    sys.exit("no 085 shards: skip")
batch, _ = td.load_shard_batch([Path(p) for p in shards])
batch.dev_hint = dev
spec, tables = td.load_cards_meta(str(ROOT / "organic/runs/085-searchgen/cards_meta.pt"), td.POOL_TSV)
model = load_model(str(td.A4_PT), spec, tables, dev)
args = SimpleNamespace(amp="none", target_tau=0.02, disagree_boost=1.0, raw_kl=0.25, ref_beta=0.1, value_blend=0.3,
                       srch_v_w=1.0, vf=0.5, minibatch=1024, len_chunks=4)
gd = td.GpuData(batch, dev)
rng = np.random.default_rng(3)
rows = rng.permutation(batch.n)[:512]
rows = rows[np.argsort(batch.a["ntok"][rows], kind="stable")]
rec = batch.a["rec"]
norm = dict(n_rows=len(rows), w_s_norm=max(float((rec[rows] == 1).sum()), 1.0), cnt_raw=max(int((rec[rows] == 2).sum()), 1),
            v_w_norm=float(len(rows)))
model.train()


def run(get):
    model.zero_grad(set_to_none=True)
    cards = model.cards()
    ob, tg = get()
    torch.manual_seed(0)
    loss, st = td.build_targets_and_loss(model, cards, ob, tg, dev, args, **norm)
    loss.backward()
    g = torch.cat([p.grad.flatten() for p in model.parameters() if p.grad is not None]).cpu()
    return ob, tg, float(loss.detach()), st.cpu().numpy(), g


# dropout off so the two paths see the same forward
for m in model.modules():
    if isinstance(m, torch.nn.Dropout):
        m.p = 0.0
ob0, tg0, l0, s0, g0 = run(lambda: td.host_chunk(batch, rows, dev))
ob1, tg1, l1, s1, g1 = run(lambda: gd.chunk(rows))
for k in ob0:
    x, y = ob0[k].cpu(), ob1[k].cpu()
    assert x.shape == y.shape, (k, x.shape, y.shape)
    assert torch.equal(x.to(y.dtype), y), k
for k in tg0:
    assert torch.equal(tg0[k].cpu().to(tg1[k].dtype), tg1[k].cpu()), k
print(f"inputs and targets identical; loss host {l0:.6f} device {l1:.6f}; grad max diff {float((g0 - g1).abs().max()):.2e}")
assert abs(l0 - l1) < 1e-5 and float((g0 - g1).abs().max()) < 1e-5 and np.allclose(s0, s1, rtol=1e-5, atol=1e-4)

# padding with zero-weight rows (fixed shapes) changes nothing
pad = np.concatenate([rows, np.repeat(rows[:1], 100)])
ob2, tg2, l2, s2, g2 = run(lambda: gd.chunk(pad, real=len(rows), T=96, O=128))
print(f"padded to {len(pad)} rows, T 96, O 128: loss {l2:.6f}; grad max diff {float((g1 - g2).abs().max()):.2e}")
assert abs(l1 - l2) < 1e-4 and float((g1 - g2).abs().max()) < 1e-4 and np.allclose(s1, s2, rtol=1e-4, atol=1e-3), (s1, s2)

# bf16 against float32
args.amp = "bf16"
ac = td.amp_check(model, gd, dev, args, rows=2048)
print("amp check:", ac)
assert ac["top_agree"] > 0.98
print("OK")
