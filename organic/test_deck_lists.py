"""Tests of deck_lists.py's rules (no engine, no downloads): python organic/test_deck_lists.py"""
import contextlib
import io
import json
import sys
import tempfile
from argparse import Namespace
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deck_lists as D  # noqa: E402

R = {"Forest": "basic", "A": "common", "B": "rare", "C": "mythic"}

MISSING_25_DEC = set((
    'Abstruse Appropriation|Aether Revolt|Ajani, Nacatl Pariah|Arena of Glory|Arna Kennerüd, Skycaptain|'
    'Azlask, the Swelling Scourge|Barbarian Ring|Bloodsoaked Insight|Cayth, Famed Mechanist|Coram, the Undertaker|Crabomination|'
    "Detective's Phoenix|Devourer of Destiny|Disa the Restless|Dismember|Disruptor Flute|Eladamri, Korvecdal|Emperor of Bones|"
    "Endurance|Estrid's Invocation|Expressive Iteration|Flare of Fortitude|Fury|Grief|Grist, Voracious Larva|"
    "Herigast, Erupting Nullkite|Invert Polarity|Jyoti, Moag Ancient|K'rrik, Son of Yawgmoth|Kaalia of the Vast|"
    "Kozilek, the Broken Reality|Laelia, the Blade Reforged|Nadu, Winged Wisdom|Nethergoyf|Omo, Queen of Vesuva|Orim's Chant|"
    'Persist|Phyrexian Tower|Powerbalance|Primal Prayers|Prismatic Ending|Ral, Monsoon Mage|Ripples of Undeath|'
    "Rosheen, Roaring Prophet|Satya, Aetherflux Genius|Shifting Woodland|Six|Solitude|Spymaster's Vault|Subtlety|"
    "The Necrobloom|Thought-Knot Seer|Ugin's Binding|Ulalek, Fused Atrocity|Ulamog, the Defiler|Volatile Stormdrake|"
    'Wastescape Battlemage|Wheel of Potential|Winter Moon'
).split("|"))


def test_problems():
    p = lambda ok, have, allow: D.problems("MH3", R, set(ok) | {"Forest"}, Counter(have), dict(allow), 1)  # noqa: E731
    assert p("ABC", {"A": 5, "B": 1, "C": 1}, {}) == []
    assert ["B (rare) can't be played" in x for x in p("AC", {"A": 5, "C": 1}, {})] == [True]
    assert ["C (mythic) is in 0 training decks" in x for x in p("ABC", {"A": 5, "B": 1}, {})] == [True]
    assert p("AC", {"A": 5, "C": 1}, {"B": ""}) == []                                     # allowed to be missing
    assert ["take it off" in x for x in p("ABC", {"A": 5, "B": 2, "C": 1}, {"B": ""})] == [True]  # the list may only shrink
    assert ["not in the boosters" in x for x in p("ABC", {"A": 5, "B": 1, "C": 1}, {"Z": ""})] == [True]
    assert ["rebuild the list" in x for x in p("ABC", {"A": 5, "C": 1}, {"B": ""})] == [True]  # playable now, list out of date
    assert p("ABC", {"A": 5, "C": 1}, {"B": "X"}) == []  # plays, but is still refused beside X
    q = D.problems("MH3", R, {"Forest", "A", "B", "C"}, Counter(A=5, C=1), {"B": "X"}, 1, {"B"})
    assert ["rebuild the list" in x for x in q] == [True]  # no longer refused beside X


def test_split_problems():
    row = lambda name, split, draft, **k: {"deck": name, "split": split, "draft": draft, "list": k}  # noqa: E731
    closed, ok = {"e": "eval", "s": "sealed"}, {"A", "B"}
    q = lambda *rows: D.split_problems("FDN", list(rows), closed, ok)  # noqa: E731
    assert q(row("1", "train", "x", A=40), row("2", "held", "e", A=39, B=1)) == []
    assert "held-out draft" in q(row("1", "train", "e", A=40))[0]
    assert "sealed" in q(row("1", "held", "s", A=40))[0]
    assert "both halves" in q(row("1", "train", "x", A=40), row("2", "held", "x", B=40))[0]
    assert len(q(row("1", "train", "x", A=40), row("2", "held", "y", A=40))) == 2
    assert "can't play" in q(row("1", "held", "y", A=39, C=1))[0]
    assert "has the split" in q(row("1", "eval", "y", A=40))[0]


def test_split():
    closed = {"e": "eval", "s": "sealed"}
    train = next(f"{i:x}" for i in range(100) if not D.held_out(f"{i:x}"))
    held = next(f"{i:x}" for i in range(100) if D.held_out(f"{i:x}"))
    d = lambda draft, wr: {"draft": draft, "wr": wr}  # noqa: E731
    assert D.split_of("FDN", d("e", 0.7), closed) == "held" and D.split_of("FDN", d("s", 0.7), closed) == "sealed"
    assert D.split_of("FDN", d(held, 0.6), closed) == "train"   # an old training deck stays one
    assert D.split_of("FDN", d(held, 0.58), closed) == D.split_of("FDN", d(held, None), closed) == "held"
    assert D.split_of("MH3", d(held, 0.7), closed) == "held" and D.split_of("MH3", d(train, 0.7), closed) == "train"


def test_files():
    for s, n in (("FDN", 286), ("MH3", 326)):
        r = D.booster(s)
        assert len(r) == n and set(D.BASICS) <= set(r) and set(r.values()) == {"basic", "common", "uncommon", "rare", "mythic"}
        assert set(D.allowed()[s]) <= set(r)
    # the allowed list only shrinks: never add a name here
    assert not D.allowed()["FDN"] and set(D.allowed()["MH3"]) <= MISSING_25_DEC
    assert Counter(D.closed_drafts("FDN").values()) == {"eval": 2097, "sealed": 409} and len(D.closed_drafts("MH3")) == 601
    # the hash split is 228's: every old MH3 held-out draft is in it
    assert all(D.held_out(x) for x in D.closed_drafts("MH3"))


@contextlib.contextmanager
def fake_engine(cards, decks):
    """A made-up engine in place of the library: cards["no"] can't be dealt, the two of cards["apart"] can't meet."""
    def refused(paths, pairs):
        held = [{c["name"] for c in json.loads(p.read_text())["cards"]} for p in paths]
        return {k for k, (a, b) in enumerate(pairs) if (held[a] | held[b]) & cards["no"] or
                any(x in held[a] | held[b] and y in held[a] | held[b] for x, y in cards["apart"])}

    names = D.BASICS + ("A", "B", "C", "X", "Y")
    fake = {"refused": refused, "booster": lambda s: {c: "common" for c in names}, "closed_drafts": lambda s: {},
            "corpus": lambda s, f: [dict(d, cards=dict(d["cards"])) for d in decks],
            "engine": lambda: {"library_sha256": cards["lib"], "card_tables_sha256": "t"},
            "refused_alone": lambda ds, tmp: D._alone([d["cards"] for d in ds], str(tmp / "a")),
            "allowed": lambda: {s: dict(cards["allow"]) for s in ("FDN", "MH3")}}
    real = {k: getattr(D, k) for k in fake}
    vars(D).update(fake)
    try:
        yield
    finally:
        vars(D).update(real)


def quietly(f, o):
    out = io.StringIO()
    code = 0
    with contextlib.redirect_stdout(out):
        try:
            f(o)
        except SystemExit as e:
            code = e.code
    return code, out.getvalue()


def test_build_compare_check():
    train = [f"{i:x}" for i in range(200) if not D.held_out(f"{i:x}")]
    held = next(f"{i:x}" for i in range(200) if D.held_out(f"{i:x}"))
    deck = lambda draft, **k: {"draft": draft, "build": 0, "time": draft, "main": "G", "splash": "", "wr": 0.5,  # noqa: E731
                               "cards": {**{b: 8 for b in D.BASICS}, **k}}
    decks = [deck(train[0], A=1), deck(train[1], A=1),        # the same list twice
             deck(held, C=1), deck(train[2], C=1),            # a training copy of a held-out deck
             deck(train[3], B=1), deck(train[4], B=1),        # one blocker, twice
             deck(train[5], B=1, Y=1),                        # two blockers
             deck(train[6], X=1, A=2), deck(train[7], C=2)]   # X plays alone, not with A
    old_engine = {"no": {"B", "Y"}, "apart": {("X", "A")}, "lib": "1", "allow": {"B": "", "Y": "", "X": "A"}}
    new_engine = {"no": {"Y"}, "apart": set(), "lib": "2", "allow": old_engine["allow"]}
    with tempfile.TemporaryDirectory() as tmp:
        old, new = f"{tmp}/old", f"{tmp}/new"
        for cards, out in ((old_engine, old), (new_engine, new)):
            with fake_engine(cards, decks):
                for s in ("FDN", "MH3"):
                    assert quietly(D.build, Namespace(set=s, out=out, corpus="", cross=200, all_decks=False))[0] == 0
        with fake_engine(new_engine, decks):
            r = D.compare_set("MH3", old, new, new_engine["allow"])
        assert r["newly_playable"] == ["B"] and r["no_longer_playable"] == []
        assert r["added"] == {"by_split": {"train": 2}, "why_not_in_old": {D.CANT: 1, D.SELF: 1}}
        assert r["lost"]["decks"] == [] and r["changed_assignments"] == {}
        o = r["blocked"]["old"]
        assert o["by_reason"][D.CANT] == {"decks": 3, "lists": 2} and o["by_reason"]["same list twice"] == {"decks": 2, "lists": 2}
        assert (o["lists_blocked_by_one_card"], o["lists_blocked_by_several_cards"], o["lists_blocked_only_by"]) == (1, 1, {"B": 1})
        assert r["blocked"]["new"]["lists_blocked_by_one_card"] == 1 and r["blocked"]["new"]["lists_blocked_only_by"] == {"Y": 1}
        assert r["exceptions_cleared"] == ["B", "X"] and r["exceptions_left"] == ["Y"]
        assert r["pair_refusals"]["exception_pairs_freed"] == [["X", "A"]]

        # the other way round the lost decks are explained
        with fake_engine(old_engine, decks):
            back = D.compare_set("MH3", new, old, old_engine["allow"])
        assert {tuple(d["blockers"]) or d["why"] for d in back["lost"]["decks"]} == {("B",), D.SELF}

        # a list built before reasons were recorded still compares
        rep = Path(old) / "mh3.report.json"
        kept = rep.read_text()
        rep.write_text(json.dumps({k: v for k, v in json.loads(kept).items() if k not in ("left_out_sha256", "refused_pairs", "allowed")}))
        with fake_engine(new_engine, decks):
            r = D.compare_set("MH3", old, new, new_engine["allow"])
        assert r["blocked"]["old"] == "not recorded" and r["added"]["why_not_in_old"] == {D.CANT: 1, "not recorded": 1}
        rep.write_text(kept)

        # check: the same build deals nothing again; another build does, though the same cards are playable
        o = Namespace(lists=old, min_decks=0)
        with fake_engine(old_engine, decks):
            _, text = quietly(D.check, o)
        assert "dealing its decks again" not in text and "X is refused beside 1 cards: A" in text
        with fake_engine({**old_engine, "apart": {("X", "A"), ("A", "C")}, "lib": "3"}, decks):
            code, text = quietly(D.check, o)
        assert code == 1 and "a match-up is now refused" in text and "1 lists were refused against themselves: 1 still are" in text
        with fake_engine({**old_engine, "apart": {("X", "A")}, "no": {"B", "Y", "C"}, "lib": "3"}, decks):
            _, text = quietly(D.check, o)
        assert "is refused against itself" in text


def test_all_decks():
    """--all-decks keeps what the engine can't play, under another name, and counts it."""
    deck = lambda draft, **k: {"draft": draft, "build": 0, "time": draft, "main": "G", "splash": "", "wr": 0.5,  # noqa: E731
                               "cards": {**{b: 8 for b in D.BASICS}, **k}}
    train = [f"{i:x}" for i in range(200) if not D.held_out(f"{i:x}")]
    held = next(f"{i:x}" for i in range(200) if D.held_out(f"{i:x}"))
    decks = [deck(train[0], A=1), deck(train[1], B=1), deck(train[2], X=1, A=1), deck(train[3], X=1, A=1), deck(held, C=1)]
    engine = {"no": {"B"}, "apart": {("X", "A")}, "lib": "1", "allow": {}}
    with tempfile.TemporaryDirectory() as tmp, fake_engine(engine, decks):
        assert quietly(D.build, Namespace(set="MH3", out=tmp, corpus="", cross=50, all_decks=True))[0] == 0
        assert not (Path(tmp) / "mh3.tsv.gz").exists()
        assert len(D.read_gz(Path(tmp) / "mh3.all.tsv.gz")) == 4
        rep = json.loads((Path(tmp) / "mh3.all.report.json").read_text())
        assert sum(rep["playable_today"].values()) == 2 and rep["refused_against_itself"] == 1
        assert rep["left_out"] == {"same list twice": 1, D.SELF: 0}
        by = {m["card"]: (m["decks"], m["only_blocker_in"]) for m in rep["missing_cards"]}
        assert by["B"] == (1, 1)


def test_refused_before():
    """A match-up refused at build is dealt again, and reported when it plays."""
    deck = lambda draft, **k: {"deck": draft, "split": "train", "list": {**{b: 8 for b in D.BASICS}, **k}}  # noqa: E731
    rows = [deck("1", X=1), deck("2", A=1)]
    cards = {"no": set(), "apart": {("X", "A")}, "lib": "1", "allow": {}}
    with tempfile.TemporaryDirectory() as tmp, fake_engine(cards, []):
        pairs = D.pairs_refused([r["list"] for r in rows], 50, Path(tmp) / "x")
        assert pairs == [tuple(sorted(D.canon(r["list"]) for r in rows))]
        rep = {"refused_pairs": pairs, "random_match_ups": 0}
        for apart, want in (({("X", "A")}, "1 still are, 0 play now"), (set(), "0 still are, 1 play now")):
            cards["apart"] = apart
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                assert D.retest("MH3", rep, rows, None, Path(tmp) / f"r{len(apart)}") == []
            assert want in out.getvalue()
        # an old report kept only the number: as many as then is no failure, more is
        cards["apart"] = {("X", "A")}
        for count, bad in ((1, 0), (0, 1)):
            with contextlib.redirect_stdout(io.StringIO()):
                got = D.retest("MH3", {"random_match_ups": 50, "random_match_ups_refused": count}, rows, None, Path(tmp) / f"o{count}")
            assert len(got) == bad


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
