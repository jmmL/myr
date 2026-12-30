"""Exp 397's helper: the right network, the right rules, the right champion, both seats with the payment planner. No engine."""
import hashlib
import json
import shutil
from argparse import Namespace
from pathlib import Path

import pytest

import crown_397 as C

REPO = Path(__file__).resolve().parent.parent
BOTS = ("organic/bots/c1.json", "organic/bots/c1w.json", "organic/bots/355-candidate.json", "organic/bots/355b/net.orgw", "organic/bots/current.json")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for f in (*BOTS, *(json.loads((REPO / b).read_text())["net"] for b in BOTS[1:3])):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / f, tmp_path / f)
    monkeypatch.setattr(C, "ROOT", tmp_path)
    return tmp_path


def refit(folder, net=C.NET, pairs=20000, at="refit"):
    for s in C.SETS:
        d = folder / f"{at}/{s}-net"
        d.mkdir(parents=True, exist_ok=True)
        (d / "open.json").write_text(s)
        (d / "rules.json").write_text(json.dumps({"net_sha256": net, "check": {"pairs": pairs}, "use": True, "open_rule": f"/elsewhere/{s}/open.json"}))
    return str(folder / at)


def make(repo, rules, **kw):
    C.make(Namespace(**{"net": "organic/bots/355b/net.orgw", "rules": rules, "champion_rules": "own", "champion": "organic/bots/c1w.json", "allow_weak": False, "trial": False} | kw))


def test_the_match_against_c1(repo):
    make(repo, refit(repo))
    new, old = (json.loads((repo / f"organic/bots/397-{x}.json").read_text()) for x in ("candidate", "champion"))
    was, plan = json.loads((repo / "organic/bots/c1w.json").read_text()), json.loads((repo / "organic/matches/397-crown.json").read_text())
    assert new["net_sha256"] == C.NET == hashlib.sha256((repo / new["net"]).read_bytes()).hexdigest()
    assert (old["net_sha256"], old["rules"]) == (was["net_sha256"], was["rules"])     # the champion keeps its own network and rules
    for s in C.SETS:
        assert new["search_settings"][s] == old["search_settings"][s] == was["search_settings"][s] | {"solver": [True, True]}
        r = json.loads((repo / new["rules"][s]["from"]).read_text())
        assert (repo / r["open_rule"]).read_text() == s                               # each set its own rule, inside the repository
        assert plan["sets"][s] == {"decks": "sealed", "pairs": 2000, "seed": C.SEEDS[s]}
    assert (plan["rule"], plan["max_loss"], plan["looks"]) == ("average", 1.5, [[1000, 2.797], [2000, 1.977]])


@pytest.mark.parametrize("kw, rules, why", [
    ({"net": "organic/bots/355-candidate.json"}, {}, "isn't the network"),
    ({}, {"net": "0" * 64}, "another network"),
    ({}, {"pairs": 200}, "a trial's rules"),
    ({"champion": "organic/bots/355-candidate.json"}, {}, "decide nothing")])
def test_what_it_refuses(repo, kw, rules, why):
    with pytest.raises(SystemExit, match=why):
        make(repo, refit(repo, **rules), **kw)
    assert not (repo / "organic/matches/397-crown.json").exists()


def test_the_champions_own_refit(repo):
    make(repo, refit(repo), champion_rules=refit(repo, C.C1, at="refit-c1"))
    old = json.loads((repo / "organic/bots/397-champion.json").read_text())
    for s in C.SETS:
        assert old["rules"][s]["from"] == f"organic/bots/397/champion/{s}/rules.json"
        assert json.loads((repo / old["rules"][s]["from"]).read_text())["net_sha256"] == C.C1
    with pytest.raises(SystemExit, match="another network"):      # the challenger's rules never go to the champion
        make(repo, refit(repo), champion_rules=refit(repo))


def test_355_needs_the_long_match(repo):
    make(repo, refit(repo), champion="organic/bots/355-candidate.json", allow_weak=True)
    plan = json.loads((repo / "organic/matches/397-crown.json").read_text())
    assert plan["looks"][-1][0] == plan["sets"]["mh3"]["pairs"] == C.SIZE["355"]
