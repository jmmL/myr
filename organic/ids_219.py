"""Exp 219 helper: python organic/ids_219.py zero IN.pt OUT.pt
Copies a checkpoint with every learned per-card vector (cards.ids.weight) set to zero. Nothing else changes."""
import sys
import torch

if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "zero":
        sys.exit(__doc__)
    ck = torch.load(sys.argv[2], map_location="cpu", weights_only=False)
    st = {k: v.clone() for k, v in ck["state"].items()}
    n = float(st["cards.ids.weight"].norm(dim=1).mean())
    st["cards.ids.weight"].zero_()
    torch.save({**ck, "state": st}, sys.argv[3])
    print(f"[219] {sys.argv[2]} -> {sys.argv[3]}: per-card vectors zeroed (mean norm was {n:.3f})", flush=True)
