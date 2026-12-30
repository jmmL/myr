"""The habit rules, the blind-spot report's numbers and the rival's targets on hand-made positions (python -m pytest organic/test_habits.py; seconds)."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import habits as H  # noqa: E402
import rival_make as R  # noqa: E402

# cards, by number: 1 land, 2 a 2-mana creature, 3 a 4-mana creature, 4 a flash creature, 5 an instant, 6 a haste creature
CARDS = np.zeros((6, 80), np.float32)
for _i, _bits, _cost in ((0, [0], 0), (1, [1], 2), (2, [1], 4), (3, [1, 34 + 11], 3), (4, [5], 1), (5, [1, 34 + 8], 3)):
    CARDS[_i, _bits] = 1
    CARDS[_i, 30] = _cost / 8
LAND, SMALL, BIG, FLASH, INSTANT, HASTE = 1, 2, 3, 4, 5, 6


def position(kind=H.PRIORITY, step=H.MAIN1, mine=True, hand=(), table=(), options=(), life=20, opp_life=20, opp_hand=3):
    """table: (card, side, power, toughness, more) with more a dict: tapped, kw, blocks. options: (what, own token or None, target token or None);
    tokens count the two players, then the table, then the hand."""
    n = 2 + len(table) + len(hand)
    ti, tf = np.zeros((n, 8), np.int32), np.zeros((n, 63), np.float32)
    ti[1, 2] = 1
    for j, (card, side, p, t, *more) in enumerate(table, 2):
        more = more[0] if more else {}
        ti[j, :3] = card, H.BATTLEFIELD, side
        tf[j, 12], tf[j, 19], tf[j, 20] = more.get("tapped", 0), p / 5, t / 5
        tf[j, 15] = more.get("sick", 0)
        ti[j, 5] = more.get("blocks", -1) + 1
        for k in more.get("kw", ()):
            tf[j, 31 + H.KW[k]] = 1
    for j, card in enumerate(hand, 2 + len(table)):
        ti[j, :2] = card, H.HAND
    oi = np.zeros((len(options), 6), np.int32)
    for j, (what, src, tgt) in enumerate(options):
        oi[j, :3] = what, 0 if src is None else src + 1, 0 if tgt is None else tgt + 1
    g = np.zeros(24, np.float32)
    g[0], g[1], g[9], g[10], g[13], g[14] = 5 / 20, mine, len(hand) / 7, opp_hand / 7, life / 20, opp_life / 20
    return {"tok_i": ti, "tok_f": tf, "opt_i": oi, "glo_f": g, "glo_i": np.array([kind, 0, step + 1, 0, 0, 0, 0, 0])}


def seen(*ps):
    T, O = (max(len(p[k]) for p in ps) for k in ("tok_i", "opt_i"))
    fill = lambda k, m: np.stack([np.pad(p[k], ((0, m - len(p[k])), (0, 0))) for p in ps])   # noqa: E731
    return H.Seen({"tok_i": fill("tok_i", T), "tok_f": fill("tok_f", T), "opt_i": fill("opt_i", O), "glo_f": np.stack([p["glo_f"] for p in ps]), "glo_i": np.stack([p["glo_i"] for p in ps]),
                   "ntok": np.array([len(p["tok_i"]) for p in ps]), "nopt": np.array([len(p["opt_i"]) for p in ps])}, CARDS)


def on(line, *ps):
    when, do, _ = H.lines(seen(*ps))[line]
    return [(bool(w), np.flatnonzero(d).tolist()) for w, d in zip(when, do)]


PASS = (H.PASS, None, None)


def test_flash_and_instants():
    flash = "flash creature in own first main phase, or pass"
    one = dict(hand=[FLASH], options=[PASS, (H.CAST, 2, None)])
    assert on(flash, position(**one), position(**one, step=H.MAIN2), position(**one, mine=False))[0] == (True, [1])
    assert [w for w, _ in on(flash, position(**one, step=H.MAIN2), position(**one, mine=False), position(hand=[SMALL], options=one["options"]))] == [False] * 3
    more = position(hand=[FLASH, LAND], options=[PASS, (H.CAST, 2, None), (H.PLAY_LAND, 3, None)])
    assert not on(flash, more)[0][0]      # another play on the menu: not a question of this alone
    end = "instant in the opponent's end step, or pass"
    assert on(end, position(hand=[INSTANT], options=one["options"], mine=False, step=H.END)) == [(True, [1])]
    s = seen(position(**one), position(**one, mine=False, step=H.END), position(**one, mine=False, step=H.MAIN1), position(hand=[SMALL], options=one["options"]))
    assert H.avoid(H.wait_flash, s).tolist() == [[False, True], [True, False], [False, False], [False, False]]


def test_after_combat():
    line = "creature without haste before combat, or pass, with an attacker ready"
    menu = dict(options=[PASS, (H.CAST, 3, None)])
    ready, tapped = [(SMALL, 0, 2, 2)], [(SMALL, 0, 2, 2, {"tapped": 1})]
    assert [w for w, _ in on(line, position(hand=[BIG], table=ready, **menu), position(hand=[BIG], table=tapped, **menu), position(hand=[HASTE], table=ready, **menu))] == [True, False, False]


def test_blocks():
    """My 3/3 before a 2/2 (wins for nothing), a 5/5 (thrown away), a first striker (left alone), and a 2/2 that is blocked already."""
    table = [(SMALL, 0, 3, 3), (SMALL, 1, 2, 2, {"tapped": 1}), (BIG, 1, 5, 5, {"tapped": 1}), (BIG, 1, 2, 2, {"tapped": 1, "kw": ["first"]}), (SMALL, 1, 2, 2, {"tapped": 1}),
             (SMALL, 0, 1, 1, {"blocks": 6})]
    options = [(H.DONE, None, None)] + [(H.BLOCK, 2, k) for k in (3, 4, 5, 6)]
    s = seen(position(H.BLOCKERS, step=6, mine=False, table=table, options=options))
    win, lose, plain = s.blocks()
    assert win.tolist() == [[False, True, False, False, False]] and lose.tolist() == [[False, False, True, False, False]] and plain.tolist() == [[False, True, True, False, False]]
    lands = [(LAND, 1, 0, 0)] * 2
    p = lambda **k: position(H.BLOCKERS, step=6, mine=False, table=table + k.pop("more", []), options=options, **k)   # noqa: E731
    a = H.avoid(H.respect_tricks, seen(p(more=lands), p(), p(more=lands, opp_hand=1), p(more=lands, life=9)))
    assert a.any(1).tolist() == [True, False, False, False]      # 11 power is coming: at 9 life it blocks


def test_swing_back():
    mine, theirs = (SMALL, 0, 2, 2), (BIG, 1, 5, 5, {"tapped": 1})
    options = [(H.ATTACK, 2, None), (H.DONE, None, None)]
    p = lambda **k: position(H.ATTACKERS, step=5, table=[mine, theirs], options=options, **k)   # noqa: E731
    s = seen(p(life=5), p(life=6), p(life=5, opp_life=2))
    assert H.avoid(H.guard, s).tolist() == [[True, False], [False, False], [False, False]]       # not lethal back; and it wins first
    assert on("attack with the last creature that could block, although the swing back would kill", p(life=5)) == [(True, [0])]
    assert H.avoid(H.all_in, s).tolist() == [[False, True]] * 3


def test_cards_in_hand():
    lands = [(LAND, 0, 0, 0)] * 4
    two = dict(hand=[SMALL, BIG, SMALL], options=[PASS, (H.CAST, 6, None), (H.CAST, 7, None), (H.CAST, 8, None)])
    assert on("biggest creature first, though two others fit the lands", position(table=lands, **two)) == [(True, [2])]
    assert H.avoid(H.small_first, seen(position(table=lands, **two))).tolist() == [[False, False, True, False]]
    five = [(LAND, 0, 0, 0)] * 5
    keep = position(table=five, hand=[LAND], options=[PASS, (H.PLAY_LAND, 7, None)])
    assert on("keep a spare land in hand, with five in play and only lands left", keep) == [(True, [0])] and H.avoid(H.hoard, seen(keep)).tolist() == [[False, True]]
    deal = lambda hand: position(H.MULLIGAN, step=0, hand=hand, options=[(10, None, None), (H.REDRAW, None, None)])   # noqa: E731
    assert [on(f"new hand for seven cards with {x}", deal([LAND] + [SMALL] * 6), deal([LAND] * 6 + [BIG])) for x in ("0 or 1 land", "5 to 7 lands")] == [[(True, [1]), (False, [1])], [(False, [1]), (True, [1])]]


def test_sealed_decks_are_left_out(tmp_path):
    import formats
    import sealed_lists
    own = next(s for s, f in formats.FORMATS.items() if "lists" in f.get("sealed", {}))
    decks = [sealed_lists.read(own)[0]["list"], {"Forest": 40}]
    files = []
    for i, cards in enumerate(decks):
        files.append(tmp_path / f"{i}.json")
        files[-1].write_text(json.dumps({"cards": [{"name": n, "count": k} for n, k in cards.items()]}))
    assert H.without_sealed(files) == files[1:]


def test_new_creatures_cannot_attack():
    s = seen(position(table=[(SMALL, 0, 2, 2, {"sick": 1})]), position(table=[(SMALL, 0, 2, 2, {"sick": 1, "kw": ["haste"]})]))
    assert s.ready().any(1).tolist() == [False, True]


def test_a_rule_never_empties_a_menu():
    s = seen(position(hand=[FLASH], options=[(H.CAST, 2, None)]), position(hand=[FLASH], options=[PASS, (H.CAST, 2, None)]))
    assert H.avoid(H.wait_flash, s).any(1).tolist() == [False, True]


def test_moved_odds():
    row, avoid = np.array([0, 0, 0, 1, 1, 2, 2]), np.array([1, 0, 0, 0, 0, 1, 0], bool)
    new, gone = R.move(np.array([.5, .3, .2, .9, .1, 1, 0], np.float32), avoid, row, 3)
    np.testing.assert_allclose(new, [0, .6, .4, .9, .1, 0, 1], atol=1e-6)
    np.testing.assert_allclose(gone, [.5, 0, 1])


def test_range_over_games():
    """Rows of one game are not independent: the range is that of the games' means."""
    x = np.repeat(np.array([0., 1.] * 50), 20)
    m, h = H.mean_over_games(x, np.repeat(np.arange(100), 20))
    assert m == .5 and h == pytest.approx(1.96 * .5 / 100 ** .5, rel=.01)


def test_wrong_way():
    row = lambda better, d, h, n=50: {"positions": n, "better": better, "new": [1, 1], "old": [1, 1], "new - old": [d, h]}   # noqa: E731
    rep = {"fdn": {"lines": {"a": row("more", -5, 3), "b": row("more", -5, 6), "c": row("less", 5, 3), "d": row("less", -5, 3), "e": row("watch", 9, 1), "f": row("less", 5, 3, 5)}}}
    assert [x.split(":")[1].strip() for x in H.wrong_way(rep, "new", "old")] == ["a", "c"]


def test_judges_stay_out_of_training(tmp_path):
    assert not set(H.TRAIN) & set(H.HELD_OUT)
    listed, net = tmp_path / "held_out.json", tmp_path / "x.orgw"
    listed.write_text(json.dumps({"rivals": [{"name": "x", "sha256": "old"}]}))
    net.write_bytes(b"x")
    R.list_held_out("x", net, listed)
    import train_a4
    with pytest.raises(SystemExit):
        train_a4.refuse_held_out([net], listed)
    assert len(json.loads(listed.read_text())["rivals"]) == 1
