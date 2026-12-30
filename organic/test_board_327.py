"""Exp 327 (--board): targets, the untouched training when it is off or detached, and what reaches the player.

  python -m pytest organic/test_board_327.py                                   # made-up rows, no engine, under a minute
  python organic/test_board_327.py --real OUT --net NET --mh3 POOL --fdn POOL  # the trainer itself on both sets' games
"""
import argparse
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_327 as B  # noqa: E402
import train_a4  # noqa: E402
import verify_273 as v  # noqa: E402
from rollout import Batch, DeviceRows  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


# --- targets on games written by hand ------------------------------------------------------------------------------------
def row(game, seat, turn, life, perms, extra=()):
    """perms: (card, controlling seat, power, toughness[, face down]); extra: raw (zone, card) tokens of other places."""
    f, i = [np.zeros(64), np.zeros(64)], [[0, 0, 0] + [0] * 5, [0, 0, 1] + [0] * 5]
    for c, s, p, t, *fd in perms:
        x = np.zeros(64)
        x[19], x[20], x[16] = p / 5, t / 5, bool(fd)
        f.append(x)
        i.append([c, B.ZB, int(s != seat)] + [0] * 5)
    for z, c in extra:
        x = np.zeros(64)
        x[19:21] = 0.4
        f.append(x)
        i.append([c, z, 0] + [0] * 5)
    g = np.zeros(24)
    g[0], g[13], g[14] = turn / 20, life[seat] / 20, life[1 - seat] / 20
    return dict(game=game, seat=seat, glo_f=g, tok_f=np.array(f), tok_i=np.array(i))


def rows(rs):
    return {"game": np.array([r["game"] for r in rs], np.int64), "seat": np.array([r["seat"] for r in rs], np.int8),
            "glo_f": np.array([r["glo_f"] for r in rs], np.float32), "ntok": np.array([len(r["tok_i"]) for r in rs], np.int16),
            "tok_f": np.concatenate([r["tok_f"] for r in rs]).astype(np.float16),
            "tok_i": np.concatenate([r["tok_i"] for r in rs]).astype(np.int16)}


G = [row(7, 0, 3, (20, 18), [(5, 0, 2, 2), (5, 0, 2, 2), (9, 0, 0, 0), (6, 1, 3, 3), (8, 1, 1, 1), (4, 1, 2, 2, 1)]),
     row(2, 1, 9, (4, 11), [(5, 1, 2, 2)]),                              # another game's row in between
     row(7, 1, 4, (20, 15), [(5, 0, 2, 2), (6, 1, 3, 3)]),               # one turn on: not yet "later"
     row(7, 1, 5, (17, 15), [(5, 0, 4, 4), (6, 1, 3, 3), (8, 0, 1, 1)]),  # two turns on, seen by the other seat
     row(7, 0, 5, (1, 1), []),                                           # later in that turn: not used
     row(7, 0, 8, (6, 2), [(5, 0, 2, 2)])]
RES = {7: (0, train_a4.END_NATURAL, 8), 2: (0, train_a4.END_NATURAL, 9)}


def test_targets_by_hand():
    a = rows(G)
    assert B.later_row(a).tolist() == [3, -1, 5, 5, 5, -1]
    t = B.targets(a, RES)
    n = B.NONE
    # row 0: one of two copies left; a land; still there; changed sides; face down
    assert t["surv"][:8].tolist() == [n, n, 0.5, 0.5, n, 1.0, 0.0, n]
    assert t["ahead_ok"].tolist() == [1, 0, 1, 1, 1, 0]
    np.testing.assert_allclose(t["ahead"][0], [17 / 20, 15 / 20, 5 / 10, 3 / 10], atol=1e-3)
    np.testing.assert_allclose(t["ahead"][2], [2 / 20, 6 / 20, 0, 2 / 10], atol=1e-3)     # seat 1's view of row 5
    # seat 0 won game 7 with 6 life, and game 2 with 4 life
    np.testing.assert_allclose(t["margin"], [.3, -.2, -.3, -.3, .3, .3], atol=1e-6)
    assert (B.targets(a, {**RES, 7: (0, train_a4.END_NATURAL + 1, 8)})["margin"][[0, 2, 3, 4, 5]] == 0).all()


def test_targets_read_public_things_only():
    """Hands, libraries, graveyards, the stack, the moves and their odds change nothing: only the battlefield, life, turns."""
    r = np.random.default_rng(0)
    base = B.targets(rows(G), RES)
    g2 = []
    for x in G:
        k = len(x["tok_i"])
        y = dict(x, glo_f=x["glo_f"].copy())
        other = [(z, int(r.integers(1, 12))) for z in (1, 3, 4, 5) for _ in range(3)]
        z = row(0, 0, 0, (0, 0), [], other)
        y["tok_f"], y["tok_i"] = np.concatenate([x["tok_f"], z["tok_f"][2:]]), np.concatenate([x["tok_i"], z["tok_i"][2:]])
        y["glo_f"][[2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15, *range(16, 24)]] = r.random(20)
        g2.append((k, y))
    t = B.targets(rows([y for _, y in g2]), RES)
    for k in ("ahead", "ahead_ok", "margin"):
        np.testing.assert_array_equal(base[k], t[k])
    keep = np.concatenate([np.arange(len(y["tok_i"])) < k for k, y in g2])
    np.testing.assert_array_equal(base["surv"], t["surv"][keep])
    assert (t["surv"][~keep] == B.NONE).all()


# --- training on made-up rows --------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def toy():
    a, res = v.toy_rows(1300)
    a["rec"][:] = 2
    a["tok_i"][:, 2] %= 2      # two sides, nothing face down, cards that come back in later rows
    a["tok_i"][:, 0] %= 30
    a["tok_f"][:, 16] = 0
    a["glo_f"][:, 0] = (np.arange(1300) % 40 // 4) / 20
    a["glo_f"][:, 13:15] = np.abs(a["glo_f"][:, 13:15])
    return a, res


def train(toy, weight=0.0, detach=False, chunks=4, resume=None, seed=5, sgd=False, **switches):
    a, res = toy
    a = {k: x.copy() for k, x in a.items()}
    batch, (adv, ret) = Batch(a), train_a4.gae(a, res, 0.95)
    model = v.model_and_opt(None)[0]
    np.random.seed(seed)
    torch.manual_seed(seed)
    args = v.ns(minibatch=512, len_chunks=chunks, vf=1.0, epochs=2, chunk_backward=True, data_device=True, board=weight, **switches)
    opt = torch.optim.SGD(model.parameters(), lr=1e-2) if sgd else torch.optim.Adam(model.parameters(), lr=1e-3, eps=1e-5)
    kw = {}
    if weight:
        kw["board"] = b = B.BoardHeads(model, detach, 1e-3).to("cpu")
        if sgd:
            b.opt = torch.optim.SGD(b.parameters(), lr=1e-2)
        if resume:
            b.load(resume)
        b.take(a, res)
    draw = float(torch.rand(1))
    st = train_a4.update(model, None, None, opt, batch, adv, ret, None, args, "cpu", **kw)
    return model, st, kw.get("board"), draw, a


def same(m1, m2):
    s1, s2 = m1.state_dict(), m2.state_dict()
    return list(s1) == list(s2) and all(torch.equal(s1[k], s2[k]) for k in s1)


def test_detached_is_the_plain_run_bit_for_bit_and_on_is_not(toy):
    m0, st0, _, d0, a0 = train(toy)
    m1, st1, b1, d1, a1 = train(toy, 1.0, detach=True)
    m2, st2, b2, d2, _ = train(toy, 1.0)
    assert d0 == d1 == d2                       # making the outputs leaves the run's random numbers where they were
    assert same(m0, m1) and not same(m0, m2)
    assert list(m0.state_dict()) == list(m2.state_dict())     # nothing is added to what is saved, exported or played
    assert "board" not in st0 and set(st1["board"]) == {"survive", "ahead", "margin"} == set(st2["board"])
    for k in st0:
        if k != "ent_kind_raw":
            assert st0[k] == st1[k], k
    for k in a0:
        np.testing.assert_array_equal(a0[k], a1[k])           # the rows themselves are not touched
    fresh = B.BoardHeads(v.model_and_opt(None)[0], True, 1e-3)
    assert not any(torch.equal(p, q) for p, q in zip(b1.parameters(), fresh.parameters()))      # both arms' outputs learn


def test_chunks_add_up_to_the_minibatch(toy):
    m1, st1, *_ = train(toy, 1.0, sgd=True)
    m2, st2, *_ = train(toy, 1.0, sgd=True, chunks=1)
    for p, q in zip(m1.parameters(), m2.parameters()):
        torch.testing.assert_close(p, q, rtol=1e-4, atol=1e-6)
    for k, x in st1["board"].items():
        assert x == pytest.approx(st2["board"][k], rel=1e-3)


KINDS = {"compile": {"compile": 1}, "few-ops": {"few_ops": True}, "both": {"compile": 1, "few_ops": True}}


@pytest.mark.parametrize("detach", [False, True], ids=["on", "detached"])
@pytest.mark.parametrize("kind", KINDS)
def test_recorded_graphs_train_the_same(toy, kind, detach):
    """--board with --compile and --few-ops (on a CPU no CUDA graphs are recorded: this checks the shapes, the dummy rows,
    the maths and that both sets of weights get their gradients, not the speed). SGD, so a lost or doubled gradient shows."""
    train_a4._COMPILED.clear()
    m1, st1, b1, *_ = train(toy, 1.0, detach, sgd=True)
    breaks = sum(torch._dynamo.utils.counters["graph_break"].values())
    m2, st2, b2, *_ = train(toy, 1.0, detach, sgd=True, **KINDS[kind])
    assert sum(torch._dynamo.utils.counters["graph_break"].values()) == breaks
    if kind != "few-ops":
        assert st2["compile"]["compiled"] > 0
    fresh = B.BoardHeads(v.model_and_opt(None)[0], detach, 1e-3)
    for p, q, r in zip(b1.parameters(), b2.parameters(), fresh.parameters()):
        assert not torch.equal(q, r)
        torch.testing.assert_close(p, q, rtol=1e-4, atol=1e-6)
    for p, q in zip(m1.parameters(), m2.parameters()):
        torch.testing.assert_close(p, q, rtol=1e-4, atol=1e-6)
    for k, x in st1["board"].items():
        assert x == pytest.approx(st2["board"][k], rel=1e-3)


def test_loss_by_hand(toy):
    """The padded survive targets sit on the right tokens, and the loss is the one written down in the report."""
    a, res = toy
    model = v.model_and_opt(None)[0].train()
    b = B.BoardHeads(model, False, 1e-3).to("cpu")
    b.take(a, res)
    t = dict(b._host)
    batch = Batch(a)
    dd = DeviceRows(batch, "cpu")
    b.upload(dd, "cpu")
    part = np.array([3, 40, 41, 700, 1299])
    idx = dd.rows(part)
    model(dd.ob(part, idx))
    h, x = b._x["tok"].detach(), b._x["sum"].detach()
    got = float(b.chunk_loss(dd, part, idx, len(part)).detach())
    s = w = m = 0.0
    for j, r in enumerate(part):
        y = t["surv"][batch.tok_off[r]:batch.tok_off[r + 1]]
        k = np.nonzero(y >= 0)[0]
        if len(k):
            z = torch.sigmoid(b.survive(torch.cat([h[j, k + 1], x[j].expand(len(k), -1)], -1)))[:, 0].detach().double().numpy()
            s -= (y[k] * np.log(z) + (1 - y[k]) * np.log(1 - z)).mean()
        p = b.whole(x[j]).detach().double().numpy()
        w += t["ahead_ok"][r] * ((p[:4] - t["ahead"][r]) ** 2).mean()
        m += (p[4] - t["margin"][r]) ** 2
    assert s > 0 and w > 0
    assert got == pytest.approx((B.W_SURVIVE * s + B.W_AHEAD * w + B.W_MARGIN * m) / len(part), rel=1e-4)


def test_player_never_sees_the_targets(toy):
    """The network's inputs are the same with and without the targets loaded, and acting keeps no hook output."""
    a, res = toy
    batch, part = Batch(a), np.arange(50)
    plain, dd = DeviceRows(batch, "cpu"), DeviceRows(batch, "cpu")
    model = v.model_and_opt(None)[0]
    b = B.BoardHeads(model, False, 1e-3).to("cpu")
    b.take(a, res)
    b.upload(dd, "cpu")
    o1, o2 = plain.ob(part, plain.rows(part)), dd.ob(part, dd.rows(part))
    assert o1.keys() == o2.keys() and all(torch.equal(o1[k], o2[k]) for k in o1)
    model.eval()
    model(o2)
    assert not b._x


def test_a_later_session_goes_on(toy):
    _, _, b, *_ = train(toy, 1.0)
    sv = copy.deepcopy(b.saved())
    n = [int(x["step"]) for x in sv["opt"]["state"].values()]
    _, _, b2, *_ = train(toy, 1.0, resume=sv)
    assert n and [int(x["step"]) for x in b2.opt.state.values()] == [2 * k for k in n]
    b2.set_lr(1e-4)          # a save brings its own rate back; this leg's replaces it
    assert [g["lr"] for g in b2.opt.param_groups] == [1e-4]


@pytest.mark.parametrize("extra, says", [(["--board", "1"], "--data-device"), (["--board-detach"], "--board-detach needs"),
                                         (["--board", "1", "--data-device", "--chunk-backward", "--row-sample", "0.5"], "--row-sample"),
                                         (["--board", "-1", "--data-device"], "0 or more")])
def test_refusals(extra, says):
    r = subprocess.run([sys.executable, str(ROOT / "organic/train_a4.py"), "--run", "/tmp/never327", *extra],
                       capture_output=True, text=True, timeout=100)
    assert r.returncode == 2 and says in r.stderr, r.stderr[-800:]


# --- the trainer itself --------------------------------------------------------------------------------------------------
def real(o):
    """Four short runs on Foundations and MH3 games together, repeatable by test_fast_gather's driver: off, off, detached:
    the same games and the same weights after every update; on: the same first games, other weights."""
    out = Path(o.real).resolve()
    out.mkdir(parents=True, exist_ok=True)

    def cmd(name, *extra, net=o.net, updates="3"):
        return [sys.executable, str(ROOT / "organic/test_fast_gather.py"), "--driver", str(out / f"{name}.jsonl"), "--run",
                str(out / name), "--init", f"{net}.pt", "--init-go", f"{net}.orgw", "--deck-pool", o.mh3, "--deck-pool2", o.fdn,
                "--share2", "0.5", "--games", "24", "--slots", "24", "--minibatch", "1024", "--lr", "3e-4", "--vf", "1.0",
                "--lam", "0.95", "--epochs", "2", "--len-chunks", "4", "--train-device", "cpu", "--data-device",
                "--chunk-backward", "--lean-rows", "--sdpa", "--threads", "1", "--eval-every", "1000", "--eval-pairs", "1",
                "--eval-threads", "1", "--updates", updates, "--hours", "0.1", *extra]
    t, R = time.time(), {}
    arms = {"off1": [], "off2": [], "detached": ["--board", "1", "--board-detach"], "on": ["--board", "1"]}
    for two in (("off1", "detached"), ("off2", "on")):
        ps = {n: subprocess.Popen(cmd(n, *arms[n]), cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for n in two}
        for n, p in ps.items():
            _, err = p.communicate(timeout=300)
            assert p.returncode == 0, err[-3000:]
            R[n] = [json.loads(x) for x in open(out / f"{n}.jsonl")]
    assert len(R["on"]) == 3
    assert R["off1"] == R["off2"], "the run does not repeat itself: no comparison possible"
    assert R["off1"] == R["detached"]
    assert R["on"][0]["block"] == R["off1"][0]["block"] and R["on"][0]["weights"] != R["off1"][0]["weights"]
    ck = {n: torch.load(out / n / "final.pt", map_location="cpu", weights_only=False) for n in arms}
    assert all(list(c["state"]) == list(ck["off1"]["state"]) and c["cfg"] == ck["off1"]["cfg"] for c in ck.values())
    assert "board" in ck["on"]["extra"] and "board" not in ck["off1"]["extra"]
    assert (out / "off1/final.orgw").read_bytes() == (out / "detached/final.orgw").read_bytes()
    assert (out / "off1/final.orgw").stat().st_size == (out / "on/final.orgw").stat().st_size
    # a later leg from each save, optimizers and all: still the same run
    ps = {n: subprocess.Popen(cmd(f"{n}_leg2", *arms[n], net=out / n / "final", updates="2"), cwd=ROOT, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True) for n in ("off1", "detached")}
    for n, p in ps.items():
        _, err = p.communicate(timeout=300)
        assert p.returncode == 0, err[-3000:]
    legs = {n: torch.load(out / f"{n}_leg2/final.pt", map_location="cpu", weights_only=False) for n in ps}
    assert (out / "off1_leg2.jsonl").read_bytes() == (out / "detached_leg2.jsonl").read_bytes()
    s1, s2 = (legs[n]["extra"]["opt"]["state"] for n in ("off1", "detached"))
    assert all(torch.equal(s1[k][x], s2[k][x]) for k in s1 for x in s1[k])
    step = [int(next(iter(q["state"].values()))["step"]) for q in (legs["detached"]["extra"]["opt"], legs["detached"]["extra"]["board"]["opt"],
                                                                   ck["detached"]["extra"]["opt"])]
    assert step[0] == step[1] > step[2]
    logs = {n: [json.loads(x) for x in open(out / n / "log.jsonl") if x.startswith('{"update"')] for n in arms}
    print("rows", [x["rows"] for x in logs["on"]], "on", [x["board"] for x in logs["on"]], "detached", [x["board"] for x in logs["detached"]])
    print(f"ok: off = off = detached, on differs only after the first update ({time.time() - t:.0f} s)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", required=True)
    ap.add_argument("--net", required=True, help="a network in the joint format, without .pt / .orgw")
    ap.add_argument("--mh3", required=True)
    ap.add_argument("--fdn", required=True)
    real(ap.parse_args())
