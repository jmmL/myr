"""Exp 200: the rule-scoring arithmetic on synthetic tables with known answers (fit_200.py)."""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch  # noqa: F401  (fit_200 loads it late; loaded here, conftest puts it on one thread)

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fit_200  # noqa: E402


def open_table(n, seed=1):
    """Hands whose true redraw gain is +0.30 when a7's value < -0.5 (on the play) / -0.4 (on the draw), else -0.15;
    two replicates of 0/1 results around it."""
    rng = np.random.default_rng(seed)
    value = rng.uniform(-1, 1, n).astype(np.float32)
    on_play = rng.integers(0, 2, n).astype(np.int8)
    g = np.where(value < np.where(on_play == 1, -0.5, -0.4), 0.30, -0.15)
    keep = rng.uniform(0.2, 0.6, (n, 1)).repeat(2, 1)
    p_keep, p_red = keep, np.clip(keep + g[:, None], 0, 1)
    k = (rng.uniform(size=(n, 2)) < p_keep).astype(np.float32)
    r = (rng.uniform(size=(n, 2)) < p_red).astype(np.float32)
    t = {"ok": np.ones(n, bool), "value": value, "on_play": on_play, "keep": k, "redraw": r,
         "keep_turnv": np.full((n, 2, 3), 9.0, np.float32), "redraw_turnv": np.full((n, 2, 3), 9.0, np.float32),
         "hvec": rng.normal(size=(n, 7, 64)).astype(np.float16), "hcard": np.ones((n, 7), np.int32),
         "vec": np.concatenate([value[:, None], rng.normal(size=(n, 127))], 1).astype(np.float16),
         "f": rng.normal(size=(n, 224)).astype(np.float32)}
    return t, g


def test_threshold_and_gain(tmp_path):
    t, g = open_table(20000)
    dbar = (t["redraw"] - t["keep"]).mean(1)
    th = fit_200.threshold_fit(t["value"], t["on_play"], dbar, np.arange(len(dbar)))
    assert abs(th[1] - -0.5) < 0.08 and abs(th[0] - -0.4) < 0.08, th
    true_gain = float((g * (g > 0)).mean())  # the ideal rule's gain: 0.30 x share below the thresholds
    red = t["value"] < np.where(t["on_play"] == 1, th[1], th[0])
    est = fit_200.mean_ci(red * dbar)
    assert est["low"] < true_gain < est["high"], (est, true_gain)
    # the replicates' product estimates E[g^2] free of luck
    prod = fit_200.mean_ci((t["redraw"] - t["keep"])[:, 0] * (t["redraw"] - t["keep"])[:, 1])
    assert prod["low"] < float((g ** 2).mean()) < prod["high"], (prod, float((g ** 2).mean()))


def test_open_end_to_end(tmp_path):
    t, g = open_table(3000, seed=2)
    np.savez(tmp_path / "chunk_0000.npz", **t)
    a = argparse.Namespace(table=str(tmp_path), out=str(tmp_path / "fit"), seed=5, passes=2, bottom_pick="",
                           bottom_bar=0.01)
    fit_200.open_(a)
    s = json.loads((tmp_path / "fit/summary.json").read_text())
    k1 = s["rules"]["k1"]["gain"]
    assert k1["low"] < float((g * (g > 0)).mean()) < k1["high"] and k1["low"] > 0, k1
    assert s["rules"]["k0"]["gain"]["mean"] == 0
    assert s["gain_low"] == s["rules"][s["pick"]]["gain"]["low"]
    assert Path(s["open_rule"]).exists() and (tmp_path / "fit/kref_open_net.json").exists()


def test_bottom_end_to_end(tmp_path):
    """Candidate 2 of every hand is best by +0.4 and a7 values it highest: b1 must find it; a7 (uniform) does not."""
    rng = np.random.default_rng(3)
    n, C = 3000, 7
    u = rng.integers(3, 7, n)
    valid = np.arange(C)[None, :] < u[:, None]
    p_win = np.where(np.arange(C)[None, :] == 2, 0.7, 0.3) * valid
    score = (rng.uniform(size=(n, 2, C)) < p_win[:, None, :]).astype(np.float32)
    score[~np.broadcast_to(valid[:, None, :], score.shape)] = np.nan
    av = np.where(np.arange(C)[None, :] == 2, 0.5, 0.0) + rng.normal(0, 0.05, (n, C))
    t = {"ok": np.ones(n, bool), "u": u.astype(np.int8), "cand": np.where(valid, np.arange(C)[None, :], -1),
         "p": (valid / u[:, None]).astype(np.float32), "av": av.astype(np.float32), "score": score,
         "turnv": np.full((n, 2, C, 3), 9.0, np.float32), "on_play": rng.integers(0, 2, n).astype(np.int8),
         "vec": rng.normal(size=(n, C, 128)).astype(np.float16), "hvec": rng.normal(size=(n, C, 6, 64)).astype(np.float16),
         "bf": rng.normal(size=(n, C, 306)).astype(np.float16)}
    np.savez(tmp_path / "chunk_0000.npz", **t)
    a = argparse.Namespace(table=str(tmp_path), out=str(tmp_path / "fit"), seed=5, passes=2, bottom_bar=0.01)
    fit_200.bottom(a)
    s = json.loads((tmp_path / "fit/bottom_pick.json").read_text())
    want = float((0.4 * (1 - 1 / u)).mean())  # best card vs a uniform pick
    b1 = s["rules"]["b1"]["gain"]
    assert b1["low"] < want < b1["high"], (b1, want)
    assert s["pick"] == "b1" and json.loads(Path(s["rule"]).read_text())["kind"] == "afterstate-value"
