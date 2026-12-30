"""The two-set ladder (organic/ladder_sets.py) without a game library: rule gain, refused pairs, the order warning."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ladder_sets as L  # noqa: E402


def test_rung_pairs_the_rule_gain(monkeypatch, tmp_path):
    (tmp_path / "a.orgw").write_bytes(b"a")

    def fake(ds, deals, ex, trace):
        on = "open_rule" in ex
        rows = [{"score": 1.0 if on and k % 4 == 0 else 0.5, "worst": 0.5, "games": 2, "stopped": [], "cut": 0, "panics": 0}
                for k in range(len(deals) // 2)]
        rows[1].update(score=None, worst=None, games=0)   # refused with and without the rules
        return rows
    monkeypatch.setattr(L.M, "play_pairs", fake)
    new = {"net": "n", "open_rule": "o", "bottom_rule": "b"}
    r = L.rung([], [0] * 400, new, tmp_path / "a.orgw", None)
    assert r["pairs"] == 198 and r["refused"] == 2                        # two engines of 100 pairs, one refusal each
    assert abs(r["rule_gain"] - 0.5 * 50 / 198) < 1e-9 and abs(r["score"] - 0.5 - r["rule_gain"]) < 1e-4
    seen = []
    monkeypatch.setattr(L.M, "play_pairs", lambda ds, deals, ex, trace: seen.append(ex) or fake(ds, deals, ex, trace))
    L.rung([], [0] * 200, new, tmp_path / "a.orgw", None, {"keep_hand": [True, False], "all_options": True})
    assert len(seen) == 2 and all(x["keep_hand"] == [True, False] and x["all_options"] for x in seen)   # with and without the rules
    assert "rule_gain" not in L.rung([], [0] * 400, {**new, "open_rule": "", "bottom_rule": ""}, tmp_path / "a.orgw", None)


def test_order_flags_only_clear_reversals():
    def row(s, c=0.01):
        return {"score": s, "low95": s - c, "high95": s + c}
    assert L.order({("mh3", "a7"): row(0.7), ("mh3", "M2"): row(0.6), ("mh3", "J2"): row(0.61)}, "mh3") == []
    assert L.order({("mh3", "M2"): row(0.56), ("mh3", "J2"): row(0.6)}, "mh3") == ["M2 0.560 < J2 0.600"]


def test_only_names_the_older_networks():
    assert L.rivals("fdn", "") == list(L.ANCHORS["fdn"]) and "c1" not in L.rivals("mh3", "")
    assert L.rivals("fdn", "a7,c1") == L.rivals("mh3", "c1,a7") == ["a7", "c1"]
    assert L.rivals("fdn", "K2,c1") == ["c1"]   # K2 plays MH3 only
    with pytest.raises(SystemExit, match="zz"):
        L.rivals("fdn", "a7,zz")


def orgw(path, rows):
    head = json.dumps({"cfg": {}, "tensors": {"card": [0, [rows, 2]]}}).encode()
    path.write_bytes(b"ORGW1\n" + len(head).to_bytes(4, "little") + head)


def test_the_ladder_builds_only_what_it_plays_for_the_engines_cards(monkeypatch, tmp_path):
    """A stored network that fits is copied; one from an older card list is made again from its .pt; anything else stops the ladder."""
    orgw(tmp_path / "old.orgw", 942)
    orgw(tmp_path / "new.orgw", 963)
    (tmp_path / "old.pt").write_bytes(b"pt")
    monkeypatch.setattr(L, "ROOT", tmp_path)
    monkeypatch.setattr(L, "here", lambda: (963, tmp_path / "cards-963-x"))
    monkeypatch.setattr(L, "JOINT", {})
    monkeypatch.setattr(L, "CROWNS", {"fits": ("new.orgw", "gone.pt"), "short": ("old.orgw", "old.pt")})
    ran = []

    def run(cmd, **_):
        ran.append([Path(str(c)).name for c in cmd])
        orgw(Path(cmd[-1]), 963 if good else 942)
    monkeypatch.setattr(L.subprocess, "run", run)
    good = True
    L.build(["fits"])
    assert not ran and L.card_rows(tmp_path / "cards-963-x/fits.orgw") == 963 and not (tmp_path / "cards-963-x/short.orgw").exists()
    monkeypatch.setitem(L.CROWNS, "gone", ("old.orgw", "gone.pt"))
    L.build(["gone"])                                              # every anchor: play the ones that are here
    with pytest.raises(SystemExit, match="gone.pt"):
        L.build(["gone"], asked=True)
    good = False
    with pytest.raises(SystemExit):
        L.build(["short"])
    assert not (tmp_path / "cards-963-x/short.orgw").exists()      # nothing half-made is left for the next run
    good = True
    L.build(["short"])
    assert L.card_rows(tmp_path / "cards-963-x/short.orgw") == 963


def test_every_crowned_network_of_the_ladder_is_in_git_with_its_source():
    import subprocess
    kept = set(subprocess.run(["git", "ls-files", "organic/bots"], cwd=L.ROOT, capture_output=True, text=True).stdout.split())
    assert {f for pair in L.CROWNS.values() for f in pair} <= kept or not kept


def test_a_changed_card_rule_gets_its_own_folder(monkeypatch):
    import numpy as np
    seen = []
    for x in (1, 1, 2):
        monkeypatch.setattr(L, "engine", lambda x=x: ("p", ["A", "B"], {"t": np.array([0, x])}))
        L.here.cache_clear()
        seen.append(L.here())
    L.here.cache_clear()
    assert seen[0] == seen[1] != seen[2] and seen[0][0] == 3
