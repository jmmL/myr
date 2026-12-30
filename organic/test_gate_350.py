"""Known answers for gate_350.py (experiments 350 and 384): needs numpy and torch, no engine.

  python -m pytest organic/test_gate_350.py -q
"""
from __future__ import annotations

import itertools
import os

import numpy as np
import pytest

os.environ.setdefault("ORGANIC_LIB", "none")
torch = pytest.importorskip("torch")
import gate_350 as G  # noqa: E402


def fake(rng, n_games=40):
    game, seat, res = [], [], {}
    for g in range(n_games):
        L = int(rng.integers(3, 30))
        game += [g] * L
        seat += rng.integers(0, 2, L).tolist()
        res[g] = (int(rng.integers(-1, 2)), G.END_NATURAL if rng.random() < .9 else 3, 9)
    game, seat = np.array(game), np.array(seat)
    o = np.argsort(rng.random(n_games)[game] + np.arange(len(game)) * 1e-9 + rng.random(len(game)) * 0, kind="stable")
    return game[o], seat[o], res


def test_no_move_terms_is_the_trainers_gae():
    rng = np.random.default_rng(1)
    game, seat, res = fake(rng)
    v = rng.uniform(-1, 1, len(game)).astype(np.float32)
    R = G.outcomes(res, game, seat)
    for lam in (0.95, 1.0):
        want = G.T.gae({"value": v, "game": game, "seat": seat}, res, lam)[0]
        np.testing.assert_allclose(G.grades(game, seat, R, v, lam=lam), want, atol=1e-6)


def slow(game, seat, R, V, u, lam, opp, r):
    """The formula at the top of gate_350.py, written out term by term."""
    out = np.zeros(len(V))
    for i in range(len(V)):
        mine = [j for j in range(len(V)) if game[j] == game[i] and seat[j] == seat[i] and j >= i]
        out[i] = u[i]
        for k, j in enumerate(mine):
            end = mine[k + 1] if k + 1 < len(mine) else len(V)
            W = sum(u[x] for x in range(j + 1, end) if game[x] == game[i] and seat[x] != seat[i]) if opp else 0.0
            v1 = V[mine[k + 1]] if k + 1 < len(mine) else R[i]
            out[i] += lam ** k * (r[j] + v1 - V[j] - u[j] + W)
    return out


@pytest.mark.parametrize("opp", [False, True])
@pytest.mark.parametrize("lam", [0.95, 1.0])
def test_grades_match_the_written_formula(opp, lam):
    rng = np.random.default_rng(2)
    game, seat, res = fake(rng, 12)
    n = len(game)
    V, u, r = rng.normal(size=n), rng.normal(size=n), rng.normal(size=n)
    R = G.outcomes(res, game, seat)
    np.testing.assert_allclose(G.grades(game, seat, R, V, u, lam, opp, r), slow(game, seat, R, V, u, lam, opp, r), atol=1e-9)


class Toy:
    """Two players move in turn (3 options, 4 moves); a hidden card (2 values, never seen by either) is dealt first. Every game is
    listed, so averages are exact. The odds depend on the moves so far; the result on the card and all moves."""

    def __init__(self, seed):
        self.rng = np.random.default_rng(seed)
        self.th = {h: self.rng.normal(0, 1, 3) for k in range(4) for h in itertools.product(range(3), repeat=k)}
        self.pay = {(c, *m): self.rng.normal() for c in range(2) for m in itertools.product(range(3), repeat=4)}

    def pi(self, h):
        e = np.exp(self.th[h])
        return e / e.sum()

    def games(self):
        for c in range(2):
            for m in itertools.product(range(3), repeat=4):
                yield c, m, 0.5 * np.prod([self.pi(m[:k])[m[k]] for k in range(4)])

    def value(self, c, h):      # player 0's average result from here
        if len(h) == 4:
            return self.pay[(c, *h)]
        return sum(p * self.value(c, h + (a,)) for a, p in enumerate(self.pi(h)))

    def true_gradient(self):
        out = {}
        for h in self.th:
            s = 1 if len(h) % 2 == 0 else -1
            reach = np.prod([self.pi(h[:k])[h[k]] for k in range(len(h))])
            q = np.array([s * 0.5 * sum(self.value(c, h + (a,)) for c in range(2)) for a in range(3)])
            p = self.pi(h)
            out[h] = reach * p * (q - p @ q)
        return out

    def run(self, V, u, lam, opp):
        """Average gradient and total second moment of the grade's gradient over every game."""
        mean, sq = {h: np.zeros(3) for h in self.th}, 0.0
        for c, m, p in self.games():
            hs = [m[:k] for k in range(4)]
            seat = np.array([0, 1, 0, 1])
            R = self.pay[(c, *m)] * np.array([1, -1, 1, -1.0])
            A = G.grades(np.zeros(4, int), seat, R, np.array([V(c, h) for h in hs]), np.array([u(c, h)[a] for h, a in zip(hs, m)]), lam, opp)
            for h, a, x in zip(hs, m, A):
                g = x * (np.eye(3)[a] - self.pi(h))
                mean[h] += p * g
                sq += p * g @ g
        return mean, sq


@pytest.mark.parametrize("opp", [False, True])
@pytest.mark.parametrize("hidden", [False, True])
def test_bad_helper_keeps_the_average_at_lambda_1(opp, hidden):
    toy = Toy(3)
    bad = {}

    def rnd(c, h, k):
        key = (c if hidden else 0, h, k)
        if key not in bad:
            bad[key] = np.random.default_rng(abs(hash(key)) % 2 ** 32).normal(0, 3, 3)
        return bad[key]

    def u(c, h):
        x = rnd(c, h, 1)
        return x - toy.pi(h) @ x
    mean, _ = toy.run(lambda c, h: rnd(c, h, 0)[0], u, 1.0, opp)
    want = toy.true_gradient()
    for h in want:
        np.testing.assert_allclose(mean[h], want[h], atol=1e-9)


def test_a_perfect_helper_is_steadier_and_right():
    toy = Toy(4)
    sg = lambda h: 1 if len(h) % 2 == 0 else -1

    def V(c, h):
        return sg(h) * toy.value(c, h)

    def u(c, h):
        q = np.array([sg(h) * toy.value(c, h + (a,)) for a in range(3)])
        return q - toy.pi(h) @ q
    zero = lambda c, h: np.zeros(3)
    want = toy.true_gradient()
    _, sq0 = toy.run(V, zero, 1.0, False)
    ma, sqa = toy.run(V, u, 1.0, False)
    mb, sqb = toy.run(V, u, 1.0, True)
    assert sqb < sqa < sq0
    for h in want:
        np.testing.assert_allclose(mb[h], want[h], atol=1e-9)
        np.testing.assert_allclose(ma[h], want[h], atol=1e-9)
    # with every move's luck taken off (both players) nothing is left but the move's own worth
    c, m = 1, (0, 2, 1, 0)
    hs = [m[:k] for k in range(4)]
    R = toy.pay[(c, *m)] * np.array([1, -1, 1, -1.0])
    U = np.array([u(c, h)[a] for h, a in zip(hs, m)])
    np.testing.assert_allclose(G.grades(np.zeros(4, int), np.array([0, 1, 0, 1]), R, np.array([V(c, h) for h in hs]), U, 1.0, True), U, atol=1e-9)


def test_acc_and_trvar():
    rng = np.random.default_rng(5)
    acc = G.Acc(["a", "b"], 8, 200)
    X = rng.normal(0, 1, (200, 2, 30)) + 1
    for x in X:
        acc.add(x, np.zeros((2, 8)))
    for i in range(2):
        want = X[:, i].var(0, ddof=1).sum()
        assert G.trvar(acc.gram[:, i, i], acc.sum[i] @ acc.sum[i], 200) == pytest.approx(want)


def test_plants_by_hand():
    """One game: seat 0 moves, seat 1 moves, seat 0 moves having drawn one card, seat 1 having lost two cards from its library."""
    tab = {"kind": np.zeros(256), "card": np.zeros(10), "draw": np.arange(10.0)}
    tab["kind"][1] = 1.0
    lib = lambda *x: list(x) + [0] * (5 - len(x))
    a = {"nopt": np.array([2, 2, 2, 2]), "ntok": np.ones(4, int), "act": np.array([0, 0, 1, 0]), "seat": np.array([0, 1, 0, 1]), "game": np.zeros(4, int),
         "opt_i": np.array([[1, 0], [0, 0]] * 4), "tok_i": np.ones((4, 1), int), "tgt": np.log(np.full(8, 0.5)),
         "own_lib": np.array([lib(3, 4, 5), lib(6, 7, 8), lib(4, 5), lib(8)]), "opp_lib": np.array([lib(6, 7, 8), lib(3, 4, 5), lib(7, 8), lib(4, 5)])}
    pay, g, mv, dr = G.plants(a, tab)
    np.testing.assert_allclose(g, [.5, .5, -.5, .5])
    np.testing.assert_allclose(mv, [.5 - .5, .5 + .5, -.5 - .5, .5])
    np.testing.assert_allclose(dr, [3 - 6, (6 + 7) - 3, 0, 0])


def make(hidden, n=6, seed=0):
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    cards = rng.normal(size=(20, 16)).astype(np.float32)
    cards[0] = 0
    h = G.Helper(cards, hidden, 5, d=32)
    for p in h.parameters():      # past the zero start
        p.data.add_(0.1 * torch.randn_like(p))
    t = lambda x: torch.from_numpy(x)
    pi = rng.dirichlet(np.ones(4), n).astype(np.float32)
    z = {"x": t(rng.normal(size=(n, 32)).astype(np.float32)), "glo": t(rng.normal(size=(n, 5)).astype(np.float32)), "value": torch.zeros(n),
         "deck_i": t(rng.integers(1, 20, (n, 6))), "deck_n": torch.ones(n, 6), "opp_hand": t(rng.integers(0, 20, (n, 7))),
         "own_lib": t(rng.integers(1, 20, (n, 48))), "opp_lib": t(rng.integers(1, 20, (n, 48))), "tok": t(rng.normal(size=(n, 9, 16)).astype(np.float32)),
         "tmask": torch.ones(n, 9, dtype=torch.bool), "opt": t(rng.normal(size=(n, 4, 16)).astype(np.float32)), "pi": t(pi), "logpi": t(np.log(pi))}
    return h.eval(), z


@pytest.mark.parametrize("hidden", [False, True])
def test_who_reads_hidden_cards(hidden):
    h, z = make(hidden)
    a = h(z)
    np.testing.assert_allclose((a[1] * z["pi"]).sum(1).detach(), 0, atol=1e-5)
    for k in ("opp_hand", "own_lib", "opp_lib"):
        b = h({**z, k: (z[k] + 3) % 20})
        same = all(torch.equal(x, y) for x, y in zip(a, b))
        assert same is (not hidden), k
    swapped = z["own_lib"].clone()
    swapped[:, [0, 1]] = swapped[:, [1, 0]]
    swapped[:, 0] = (swapped[:, 1] % 19) + 1
    assert torch.equal(h({**z, "own_lib": swapped})[0], a[0]) is (not hidden)
