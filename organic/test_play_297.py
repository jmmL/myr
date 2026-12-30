"""Exp 297's match: its decks, its looks and the bot it is built on. No engine, no network."""
import csv
import gzip
import hashlib
import json
from argparse import Namespace

import pytest

import match_297
import play_297 as p


def pool(tmp, monkeypatch):
    d = tmp / "pool/decks"
    d.mkdir(parents=True)
    (d / "a.json").write_text(json.dumps({"notes": "17lands FDN PremierDraft deck old:0, x",
                                          "cards": [{"name": "Bear", "count": 23}, {"name": "Elf", "count": 1},
                                                    {"name": "Forest", "count": 16}]}))
    monkeypatch.setattr(p, "POOL_TSV", tmp / "pool/pool.tsv")


def games(tmp, rows):
    f = tmp / "g.csv.gz"
    with gzip.open(f, "wt", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["draft_id", "user_game_win_rate_bucket", "main_colors", "deck_Bear", "deck_Elf", "deck_Forest", "deck_New"])
        w.writerows(rows)
    return f


def test_decks(tmp_path, monkeypatch):
    pool(tmp_path, monkeypatch)
    monkeypatch.setattr(p, "N_DECKS", 3)
    rows = [["old", .58, "G", 22, 2, 16, 0], ["same", .58, "G", 23, 1, 16, 0], ["new", .58, "G", 20, 3, 16, 1],
            ["small", .58, "G", 20, 3, 16, 0], ["good1", .58, "G", 20, 4, 16, 0], ["good1", .58, "G", 19, 5, 16, 0],
            ["good2", .56, "G", 18, 6, 16, 0], ["good3", .56, "G", 17, 7, 16, 0], ["top", .6, "G", 16, 8, 16, 0], ["none", "", "G", 16, 8, 16, 0]]
    a = Namespace(out=tmp_path / "o", games=games(tmp_path, rows))
    p.do_decks(a)
    ds = [json.loads(x) for x in (a.out / "decks.jsonl").read_text().splitlines()]
    assert [d["cards"][0]["count"] for d in ds] == [20, 18, 17]   # the first bucket first, one deck a draft
    assert [f.name for f in p.fresh(a.out)] == [d["name"] + ".json" for d in ds]
    with pytest.raises(SystemExit, match="chosen once"):
        p.do_decks(a)
    monkeypatch.setattr(p, "N_DECKS", 4)
    with pytest.raises(SystemExit, match="only 3 fresh"):
        p.do_decks(Namespace(out=tmp_path / "o2", games=a.games))
    assert not (tmp_path / "o2/decks.jsonl").exists()


def scores(n, wins, losses):
    """wins and losses per 100 pairs, spread evenly."""
    return {k: 1.0 if k % 100 < wins else 0.0 if k % 100 < wins + losses else 0.5 for k in range(n)}


def test_looks():
    assert p.judge(scores(6000, 14, 8), 2000)["verdict"] == "keep"
    assert [x["verdict"] for x in p.judge(scores(6000, 10, 8), 6000)["looks"]] == ["play on", "keep"]
    assert p.judge(scores(6000, 8, 9), 6000)["looks"][-1]["planned"] == 2000   # below 0.500: over at the first look
    assert p.judge(scores(6000, 8, 8), 2000)["verdict"] == "play on"
    assert p.judge(scores(6000, 8, 8), 6000)["verdict"] == "stop: no gain"     # below 0.502 at 4,000
    assert p.judge(scores(6000, 8, 14), 6000)["verdict"] == "discard"
    with pytest.raises(SystemExit, match="only 1900"):
        p.judge(scores(1900, 9, 8), 2000)


def test_base_of_305(tmp_path):
    (tmp_path / "net.orgw").write_bytes(b"net")
    plan = {"sha256": hashlib.sha256(b"net").hexdigest()[:12], "open_rule": "", "bottom_rule": "", "worlds": 56}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    ex = match_297.config(str(tmp_path), True)
    assert (ex["playout"], ex["opp_playout"], ex["look_ext"], ex["open_rule"]) == (56, 56, [True, False], ["", ""])
    assert ex["go_net"] == [str(tmp_path / "net.orgw")] * 2
    assert match_297.config(str(tmp_path), True, {"playout": 48})["opp_playout"] == 56
    (tmp_path / "net.orgw").write_bytes(b"other")
    with pytest.raises(SystemExit, match="not the network"):
        match_297.config(str(tmp_path), True)
