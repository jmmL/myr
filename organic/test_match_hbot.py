"""organic/match_hbot.py: the bot's settings on its one seat, and how results are read. No game library needed."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_hbot as H  # noqa: E402
import match_sets as M  # noqa: E402

C1 = "organic/bots/c1.json"


@pytest.mark.parametrize("side", M.SETS)
def test_the_bot_plays_as_its_file_says(side):
    want = json.loads(M.resolved_file(C1).read_text())["sets"][side]
    ex = H.config(C1, side, "search", None)
    assert not [k for k in ex if k.startswith("opp_") and not k.startswith("opp_belief")]
    for k, v in want["settings"].items():
        assert ex[k] == ([v] if k in M.PAIRS else v), k
    for k, name in (("net", "go_net"), ("open_rule", "open_rule"), ("bottom_rule", "bottom_rule")):
        assert ex[name] == [str(M.ROOT / want["files"][k]["path"])]
    raw = H.config(C1, side, "raw", None)
    assert raw["open_rule"] == [""] and raw["keep_hand"] == [True] and raw["all_options"] is True and "playout" not in raw
    assert H.config(C1, side, "open", None) == {**raw, "open_rule": ex["open_rule"], "bottom_rule": ex["bottom_rule"]}


def lines(f, rows, key="k"):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("".join(json.dumps({"pair": k, "key": key, "games": g}) + "\n" for k, g in rows.items()))


def test_parts_are_joined_and_compared_pair_by_pair(tmp_path):
    lines(tmp_path / "new/kaggle/p0/hbot/fdn/raw/p_0_2.jsonl", {0: [1, 1], 1: [1, 0]})
    lines(tmp_path / "new/kaggle/p1/hbot/fdn/raw/p_2_4.jsonl", {2: [0, 0], 3: [1, 1]})
    lines(tmp_path / "old/raw/p_0_3.jsonl", {0: [1, 0], 1: [1, 0], 2: [0, 0]})
    new, old = H.pairs(tmp_path / "new", "fdn", "raw"), H.pairs(tmp_path / "old", "", "raw")
    assert sorted(new) == [0, 1, 2, 3] and not H.pairs(tmp_path / "new", "mh3", "raw")
    d = H.less(new, old)
    assert d["pairs"] == 3 and d["diff"] == pytest.approx(0.1667, abs=1e-4)
    lines(tmp_path / "new/again/fdn/raw/p_0_1.jsonl", {0: [0, 0]})
    with pytest.raises(SystemExit, match="twice"):
        H.pairs(tmp_path / "new", "fdn", "raw")


@pytest.mark.parametrize("bad, saved", [({3}, 39), (set(range(40)), 0)])
def test_a_failed_pair_does_not_lose_the_others(tmp_path, monkeypatch, bad, saved):
    played = []

    def games(ds, deals, ex, batch):
        k = deals[0]
        played.append(k)
        if k in bad:
            raise RuntimeError("refused")
        return [1, 0], {"ends": {"life": 2}}

    monkeypatch.setattr(H, "games", games)
    monkeypatch.setattr(H, "paired_deals", lambda n, *_: [i // 2 for i in range(2 * n)])
    monkeypatch.setattr(H, "sha", lambda f: "0")
    monkeypatch.setattr(M, "eval_decks", lambda *_: [])
    monkeypatch.setattr(M, "check_lib", lambda ex: None)
    monkeypatch.setattr(M, "check_imagined", lambda side: None)
    monkeypatch.setattr(M, "check_tables", lambda *a: None)
    monkeypatch.setattr(M, "file_sha", lambda f: M.bot(C1, "mh3")["net_sha256"])
    a = SimpleNamespace(bot=M.ROOT / C1, set="mh3", arm="search", out=tmp_path, from_=0, to=40, hours=1, workers=1)
    with pytest.raises(SystemExit, match="failed, the first at pair"):
        H.do_play(a)
    assert len(H.pairs(tmp_path, "mh3", "search")) == saved
    assert len(played) == 40 if saved else len(played) < 40
    bad.clear()
    H.do_play(a)
    assert sorted(H.pairs(tmp_path, "mh3", "search")) == list(range(40))
