"""Exp 213: a7 as a PyTorch network built from its Go export (.orgw) alone, and back.

The .orgw (organic/export_go.py) holds every tensor of the network except the card encoder, plus the card encoder's
output as two fixed tables (card [C, d], ab [C*A, d]). So a network built from it plays and scores exactly like the
checkpoint, and fine-tuning anything after the card encoder (value head, or the whole trunk) needs no .pt and no
engine: Model.forward runs on this module with cards=(card, ab) given. write_orgw() puts changed tensors back into a
copy of the source file's header, so the Go forward (look-ahead player, search) reads the new value output directly.

  net = OrgwNet.load("organic/runs/170-retrain-corrected/pick/final.orgw")
  logits, value = net(ob)               # ob: to_tensors()/Batch.tensors() dict
  emb = net.value_input(ob)             # [B, 2d]: what the value head reads (hg, hpool)
  write_orgw(net, "out.orgw", like="final.orgw")
"""
from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import Model, mlp  # noqa: E402

MAGICS = (b"ORGW1\n", b"ORGW2\n", b"ORGW3\n", b"ORGW4\n")


def read_orgw(path):
    """(magic, header dict {"cfg", "tensors"}, {name: np.ndarray float32})."""
    with open(path, "rb") as f:
        magic = f.readline()
        if magic not in MAGICS:
            raise ValueError(f"{path}: not an .orgw file ({magic[:8]!r})")
        n = struct.unpack("<I", f.read(4))[0]
        header = json.loads(f.read(n))
        data = np.frombuffer(f.read(), dtype="<f4")
    out = {}
    for k, (off, shape) in header["tensors"].items():
        size = int(np.prod(shape)) if shape else 1
        out[k] = data[off:off + size].reshape(shape).copy()
    return magic, header, out


class _Cfg:
    def __init__(self, cfg):
        self.__dict__.update(cfg)
        self.incoming_targets = bool(cfg.get("incoming_targets", False))
        self.own_deck = bool(cfg.get("own_deck", False))
        self.opt_layers = int(cfg.get("opt_layers", 0) or 0)


class OrgwNet(nn.Module):
    """Model's forward on parameters read from an .orgw (only ORGW1 nets: no own deck, no option layers, no incoming
    targets; a7 is ORGW1). Same attribute names as Model, so state_dict keys match the export's tensor names."""

    forward_model = Model.forward
    if hasattr(Model, "_globals"):  # exp 273 split the summary token's input out of Model.forward (older boxes lack it)
        _globals = Model._globals
    _value = Model._value
    encode = Model.encode
    gather = staticmethod(Model.gather)

    def __init__(self, header, t):
        super().__init__()
        cfg = _Cfg(header["cfg"])
        if cfg.incoming_targets or cfg.own_deck or cfg.opt_layers:
            raise ValueError("OrgwNet supports plain (ORGW1) networks only")
        self.cfg = cfg
        d = cfg.d
        A = int(header["cfg"]["abilities"])
        self.register_buffer("card", torch.from_numpy(t["card"]))
        self.register_buffer("ab", torch.from_numpy(t["ab"]).reshape(-1, A, d))
        emb = lambda k: nn.Embedding(*t[k + ".weight"].shape)  # noqa: E731
        lin = lambda k, bias=True: nn.Linear(t[k + ".weight"].shape[1], t[k + ".weight"].shape[0], bias=bias)  # noqa: E731
        for k in ("zone", "ctrl", "stack_kind", "decision", "choice", "step", "tgt_slot", "act", "mode"):
            setattr(self, k, emb(k))
        for k in ("tok_lin", "glo_lin", "opt_lin"):
            setattr(self, k, lin(k))
        for k in ("ptr_att", "ptr_blk", "ptr_tgt", "opt_src", "opt_tgt", "opt_ab"):
            setattr(self, k, lin(k, bias=False))
        self.tok_norm, self.out_norm = nn.LayerNorm(d), nn.LayerNorm(d)
        layer = nn.TransformerEncoderLayer(d, cfg.heads, cfg.ff, 0.0, activation="gelu", batch_first=True,
                                           norm_first=True)
        self.trunk = nn.TransformerEncoder(layer, cfg.layers, enable_nested_tensor=False)
        self.none = nn.Parameter(torch.zeros(d))
        self.score = mlp(2 * d, d, 1)
        self.value = mlp(2 * d, d, 1)
        self.incoming_target = None
        self.inputs3 = False   # exp 271's inputs are written as another kind of file
        self.glo_nf0 = self.glo_lin.in_features
        self.deck = None
        self.opt_attn = None
        self._cards = None
        sd = {k: torch.from_numpy(v) for k, v in t.items() if k not in ("card", "ab")}
        missing, extra = self.load_state_dict(sd, strict=False)
        missing = [m for m in missing if m not in ("card", "ab")]
        if missing or extra:
            raise ValueError(f"orgw tensors do not match the network: missing {missing}, extra {extra}")
        self._vin = None
        self.value.register_forward_pre_hook(self._grab)

    def _grab(self, mod, inp):
        self._vin = inp[0]

    @classmethod
    def load(cls, path, device="cpu"):
        _, header, t = read_orgw(path)
        return cls(header, t).to(device)

    def forward(self, ob):
        return self.forward_model(ob, cards=(self.card, self.ab))

    def value_input(self, ob):
        """[B, 2d]: the value head's input (hg, hpool) for these rows."""
        self.forward(ob)
        return self._vin

    def trunk_params(self):
        return [p for n, p in self.named_parameters() if not n.startswith("value.")]


def write_orgw(net: nn.Module, path, like):
    """Write net's tensors in `like`'s layout (same magic, cfg, tensor order and shapes): every tensor named in the
    source header is taken from net.state_dict() (card / ab from the source: the card encoder is never trained here)."""
    magic, header, src = read_orgw(like)
    sd = {k: v.detach().float().cpu().numpy() for k, v in net.state_dict().items()}
    blobs = []
    for k, (off, shape) in header["tensors"].items():
        a = src[k] if k in ("card", "ab") else sd[k]
        if list(a.shape) != list(shape):
            raise ValueError(f"{k}: shape {list(a.shape)} != {shape}")
        blobs.append((off, a.astype("<f4").ravel()))
    h = json.dumps(header).encode()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(magic)
        f.write(struct.pack("<I", len(h)))
        f.write(h)
        for _, b in sorted(blobs, key=lambda x: x[0]):
            f.write(b.tobytes())
    tmp.rename(path)
    return path
