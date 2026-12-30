"""The decks search imagines opponents from (organic/imagined_lists.py). No game library needed."""
import gzip
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import formats as F  # noqa: E402
import imagined_lists as I  # noqa: E402
import match_sets as M  # noqa: E402

PLAN = M.ROOT / "organic/matches/crown-template.json"


def test_the_file_keeps_its_rules():
    I.check("mh3")
    assert len({c for r in I.read("mh3") for c in r["list"]}) == 325   # every draftable card but Disruptor Flute


def test_an_edited_file_is_refused(tmp_path, monkeypatch):
    text = gzip.decompress(I.path("mh3").read_bytes()).decode()
    (tmp_path / "x.gz").write_bytes(gzip.compress(text.replace("|1 ", "|2 ", 1).encode()))
    monkeypatch.setattr(I, "path", lambda s: tmp_path / "x.gz")
    with pytest.raises(SystemExit, match="edited"):
        I.read("mh3")


def test_a_match_gets_the_new_mh3_list(tmp_path, monkeypatch):
    """The engine's table and deck files hold exactly the lists, MH3's and Foundations'."""
    monkeypatch.setattr(I.tempfile, "gettempdir", lambda: str(tmp_path / "temp"))
    p = M.load(PLAN)
    ex = M.config(p, "mh3", tmp_path / "out")
    mh3, fdn = map(Path, ex["opp_belief_pools"])
    assert all(x.is_relative_to((tmp_path / "temp").resolve()) for x in (mh3, fdn))
    assert not (tmp_path / "out").exists()   # Kaggle hands back every file of the results folder
    rows = [ln.split("\t") for ln in mh3.read_text().splitlines()]
    assert rows[0] == ["deck", "split", "colors", "main_colors", "cards"] and {r[1] for r in rows[1:]} == {"train"}
    want = {r["deck"]: r["list"] for r in I.read("mh3")}
    got = {r[0]: {c["name"]: c["count"] for c in json.loads((mh3.parent / "decks" / f"{r[0]}.json").read_text())["cards"]} for r in rows[1:]}
    assert got == want
    assert M.config(p, "fdn", tmp_path)["opp_belief_pool"] == str(fdn)
    monkeypatch.setattr(M, "sha", lambda f: "x")
    assert M.key(p, "mh3", ex) == M.key(p, "mh3", {**ex, "opp_belief_pools": ["another"]})   # the list isn't in a match's key


def test_the_package_carries_the_list():
    assert F.FORMATS["mh3"]["imagined_lists"] in M.files(M.load(PLAN))


def test_an_engine_that_refuses_a_deck_is_refused(monkeypatch):
    """It would leave the deck out of the imagined ones without a word."""
    monkeypatch.setattr(M.imagined_lists.D, "refused", lambda paths, pairs: {3})
    with pytest.raises(SystemExit, match="mh3: the engine refuses 1 of the 6064 imagined decks"):
        M.check_imagined("mh3")
    with pytest.raises(SystemExit, match="fdn: the engine refuses"):
        M.check_imagined("fdn")
