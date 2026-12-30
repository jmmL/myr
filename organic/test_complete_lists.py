"""The loaders refuse deck lists and pools that lack draftable cards (rule of 30 Dec 2026)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "organic"))
import deck_lists as D  # noqa: E402
import draw_decks  # noqa: E402
import formats as F  # noqa: E402

OLD = ROOT / "organic/pools/bo1-dec25"


def test_the_old_mh3_list_is_refused(monkeypatch, tmp_path):
    monkeypatch.delenv(D.OLD_OK, raising=False)
    with pytest.raises(SystemExit, match="lacks 59 of MH3's draftable cards"):
        D.read_list(str(OLD), "MH3")
    with pytest.raises(SystemExit, match="lacks 59 of MH3"):
        draw_decks.decks(OLD / "mh3.tsv.gz", "held", 5, 1, tmp_path / "x")
    assert not (tmp_path / "x").exists()


def test_the_complete_lists_are_accepted(monkeypatch):
    monkeypatch.delenv(D.OLD_OK, raising=False)
    for s in ("FDN", "MH3"):
        rows = D.read_list(str(D.CURRENT), s)
        assert {c for r in rows for c in r["list"]} >= set(D.booster(s))


def test_a_run_may_name_the_old_list(monkeypatch):
    monkeypatch.setenv(D.OLD_OK, str(OLD / "mh3.tsv.gz"))
    assert D.read_list(str(OLD), "MH3")
    monkeypatch.setenv(D.OLD_OK, str(OLD / "fdn.tsv.gz"))   # naming another file lets nothing through
    with pytest.raises(SystemExit):
        D.read_list(str(OLD), "MH3")


def test_an_old_pool_is_refused_and_a_drawn_one_is_not(monkeypatch, tmp_path):
    monkeypatch.delenv(D.OLD_OK, raising=False)
    for folder, refused in ((Path(F.FORMATS["mh3"]["pool"]).parent.name, True), ("bo1-mh3", False)):
        d = tmp_path / folder
        (d / "decks").mkdir(parents=True)
        (d / "decks/a.json").write_text(json.dumps({"cards": [{"name": "Forest", "count": 40}]}))
        (d / "pool.tsv").write_text("deck\tsplit\na\ttrain\n")
        if refused:
            with pytest.raises(SystemExit, match="draftable"):
                D.check_pool(d / "pool.tsv")
        else:
            D.check_pool(d / "pool.tsv")
