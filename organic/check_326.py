"""Exp 326: a small training run on the Mac's GPU from inside the queue's limits. It learns a fixed rule with a small transformer,
compares the first loss with the processor's, and writes result.json. About a minute.

    python organic/check_326.py --out organic/runs/326-queue-self-run/gpu.json"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import heavy_guard  # noqa: E402

heavy_guard.check()          # caps the GPU's memory at what the job booked; must come before torch

import torch  # noqa: E402
import torch.nn as nn  # noqa: E402
import torch.nn.functional as F  # noqa: E402


class Net(nn.Module):
    def __init__(self, d: int = 128, layers: int = 3):
        super().__init__()
        self.emb = nn.Embedding(64, d)
        self.body = nn.TransformerEncoder(nn.TransformerEncoderLayer(d, 4, 4 * d, dropout=0.0, batch_first=True), layers, enable_nested_tensor=False)
        self.out = nn.Linear(d, 2)

    def forward(self, x):
        return self.out(self.body(self.emb(x)).mean(1))


def batch(n: int, gen: torch.Generator):
    x = torch.randint(0, 64, (n, 32), generator=gen)
    return x, ((x < 32).sum(1) > 16).long()          # are most of the tokens in the lower half?


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--device", default="mps")
    ap.add_argument("--steps", type=int, default=400)
    a = ap.parse_args()
    if a.device == "mps" and not torch.backends.mps.is_available():
        sys.exit("the GPU can't be reached from this job")
    torch.manual_seed(326)
    gen = torch.Generator().manual_seed(326)
    net = Net()
    x, y = batch(512, gen)
    with torch.no_grad():
        cpu = F.cross_entropy(net(x), y).item()
        net.to(a.device)
        gpu = F.cross_entropy(net(x.to(a.device)), y.to(a.device)).item()
    opt = torch.optim.AdamW(net.parameters(), lr=1e-3)
    t = time.monotonic()
    for _ in range(a.steps):
        bx, by = batch(512, gen)
        loss = F.cross_entropy(net(bx.to(a.device)), by.to(a.device))
        opt.zero_grad()
        loss.backward()
        opt.step()
    last = loss.item()
    x, y = batch(4096, gen)
    with torch.no_grad():
        acc = (net(x.to(a.device)).argmax(1).cpu() == y).float().mean().item()
    out = {"device": a.device, "torch": torch.__version__, "first_loss_cpu": cpu, "first_loss_device": gpu, "last_loss": last,
           "accuracy": acc, "steps": a.steps, "seconds": round(time.monotonic() - t, 1)}
    if a.device == "mps":
        out["gpu_memory_gb"] = round(torch.mps.driver_allocated_memory() / 1e9, 2)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out))
    if abs(cpu - gpu) > 1e-3 or acc < 0.9:
        sys.exit("the GPU's numbers are wrong: the first losses differ, or it didn't learn")


if __name__ == "__main__":
    main()
