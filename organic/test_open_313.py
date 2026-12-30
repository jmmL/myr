"""Exp 313: which network gets the rules, when the rules are used, and what a refused MH3 pairing does to the tables and
the check. No game library needed."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eval_200  # noqa: E402
import open_313  # noqa: E402
import open_table_200 as T  # noqa: E402


def test_no_verdict_on_mh3_stops(tmp_path):
    (tmp_path / "result_mh3600.json").write_text(json.dumps(
        {"verdict": "no verdict", "too_slow": False, "looks": [{"no_verdict": ["9 crashes"]}]}))
    with pytest.raises(SystemExit, match="no verdict"):
        open_313.winner(tmp_path)


def put(d, n, verdict, slow=False):
    (d / f"result_mh3{n}.json").write_text(json.dumps({"verdict": verdict, "too_slow": slow}))


def test_winner_follows_311(tmp_path):
    with pytest.raises(SystemExit):
        open_313.winner(tmp_path)                      # nothing read yet
    put(tmp_path, 600, "play on")
    with pytest.raises(SystemExit):
        open_313.winner(tmp_path)                      # the look didn't decide it
    put(tmp_path, 1200, "inconclusive")
    assert open_313.winner(tmp_path) == "j2"
    put(tmp_path, 1200, "win")
    with pytest.raises(SystemExit):
        open_313.winner(tmp_path)                      # the Foundations check is missing
    (tmp_path / "result_fdn.json").write_text('{"verdict": "fail"}')
    assert open_313.winner(tmp_path) == "j2"
    (tmp_path / "result_fdn.json").write_text('{"verdict": "no verdict", "no_verdict": ["9 crashes"]}')
    with pytest.raises(SystemExit, match="no verdict"):
        open_313.winner(tmp_path)
    (tmp_path / "result_fdn.json").write_text('{"verdict": "pass"}')
    assert open_313.winner(tmp_path) == "k2"
    put(tmp_path, 1200, "win", slow=True)
    assert open_313.winner(tmp_path) == "j2"


@pytest.mark.parametrize("low,use", [(0.5001, True), (0.5, False), (0.0, False)])
def test_rules_need_a_proven_gain(tmp_path, low, use):
    (tmp_path / "open_fit").mkdir()
    (tmp_path / "open_fit/open_rule.json").write_text('{"kind": "value-threshold"}')
    net = tmp_path / "net.orgw"
    net.write_bytes(b"x")
    (tmp_path / "open_eval.json").write_text(json.dumps(
        {"pairs": 1, "refused_pairs": 0, "score": 0.51, "ci95": 0.01, "low": low, "redraw_share": 0.2,
         "unchanged_mismatch": 0, "deck_pool": "p"}))
    r = open_313.rules(tmp_path, net)
    assert r["use"] is use and bool(r["open_rule"]) is use and bool(r["bottom_rule"]) is use
    assert not use or Path(r["open_rule"]).read_text() == '{"kind": "value-threshold"}'


def log(deal, leg):
    return {"deal": deal, "hand": list(range(7)), "hand_vec": [[0.0] * T.DV] * 7, "hand_cards": list(range(7)),
            "vec": [0.0] * T.D2, "f": [0.0] * 4, "value": 0.1, "on_play": True, "mulls": leg, "bottom": [3] if leg else [], "turn_v": [0.5] * 3}


def test_a_refused_deal_drops_the_whole_hand(monkeypatch):
    def fake(decks, deals, net, slots, extra=None):
        ends = {k: (1.0, 0, 5) for k in range(len(deals)) if k not in (4, 5)}   # hand 1, first replicate: both legs
        return ends, {k: log(k, k % 2) for k in ends}, {"Games": len(ends), "Natural": len(ends)}
    monkeypatch.setattr(T, "run_deals", fake)
    out, st = T.open_chunk([None], T.draw_hands(3, 1, 1, False), "net", 8, "", 32)
    assert out["ok"].tolist() == [True, False, True] and st["refused_hands"] == 1 and st["bad_hands"] == 0


class FakeEnv:
    """A pool where deck 1 can't be dealt: its deals never start and are counted as BadDeals."""
    hide = 0

    def __init__(self, decks, batch, opp, deals, max_decisions=0, extra=None):
        self.ids = [k for k, d in enumerate(deals) if 1 not in d[:2]]
        self.bad, self.done = len(deals) - len(self.ids) - self.hide, False

    def bind_search(self):
        pass

    def obs(self):
        ids = [] if self.done else self.ids
        n = max(len(ids), 1)
        o = {k: np.zeros(n, np.int64) for k in ("end_deal", "end_winner", "end_code", "end_seat", "end_turns", "active")}
        o["end_game"] = np.full(n, 0 if ids else -1)
        o["end_deal"][:len(ids)] = ids
        o["end_code"][:] = eval_200.END_NATURAL
        self.done = True
        return o

    search_reset = search_step = obs

    def open_log(self):
        return [{"deal": k, "on_play": True} for k in self.ids]

    def stats(self):
        return {"BadDeals": self.bad, "Natural": len(self.ids), "Games": len(self.ids)}

    def close(self):
        pass


def test_the_check_leaves_refused_pairs_out(monkeypatch):
    monkeypatch.setattr(eval_200, "Env", FakeEnv)
    a = SimpleNamespace(net="n", seed=1, open_rule="", bottom_rule="", yard_open="", yard_bottom="")
    deals = [(k % 40, 2, k, j) for k in range(200) for j in (0, 1)]
    r = eval_200.raw_arm([None] * 40, deals, a, False)
    assert r["refused_pairs"] == 5 and r["first_hands"] == 390 and r["unchanged_mismatch"] == 0
    with pytest.raises(RuntimeError):                  # the classify and search modes take no refusals
        eval_200.play([None] * 40, deals, a, {})
    monkeypatch.setattr(FakeEnv, "hide", 1)            # a lost game that the engine did not count as refused
    with pytest.raises(RuntimeError):
        eval_200.play([None] * 40, deals, a, {}, refused_ok=True)
    with pytest.raises(RuntimeError):
        monkeypatch.setattr(T, "Env", FakeEnv)
        T.run_deals([None] * 40, [(*d, 0, 0, 0, 0) for d in deals], "n", 8)
