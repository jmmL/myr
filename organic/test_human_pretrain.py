import numpy as np

from human_pretrain import (ATTACK, BLOCK, CAST, Card, Encoder, View, action_rows,
                            after_basic_land, opening_rows, positions)


def fixture():
    cards = {
        11: Card(1, True, False, 0, 0, 0, "", ("G",), True),
        12: Card(2, False, True, 1, 2, 1, "{G}", ()),
        13: Card(3, False, True, 1, 1, 1, "{G}", ()),
    }
    return Encoder(cards)


def test_candidate_hands_and_exact_bottom():
    enc = fixture()
    meta = {"won": True, "on_play": True, "num_mulligans": 1, "opp_num_mulligans": 0,
            "opening_hand": "11|11|11|12|12|13"}
    hands = [{"candidate": 1, "hand": "11|11|11|11|11|11|11"},
             {"candidate": 2, "hand": "11|11|11|12|12|13|13"}]
    first, second, bottom = list(opening_rows(meta, hands, enc, 1.))
    assert first["target"].tolist() == [0., 1.]
    assert second["target"].tolist() == [1., 0.]
    assert bottom["target"].tolist() == [0., 0., 0., 0., 0., 0.5, 0.5]


def test_cast_after_known_basic_land_and_no_future_spells():
    enc = fixture()
    view = View.opening([11, 12], 7, True)
    view.turn = 1
    raw = {"side": "user", "cards_drawn": None, "cards_tutored": None, "lands_played": "11",
           "creatures_cast": "12", "non_creatures_cast": None, "user_instants_sorceries_cast": None,
           "creatures_attacked": None, "eot_user_cards_in_hand": "13"}
    rows = list(action_rows(view, raw, enc, 1.))
    assert len(rows) == 2
    assert rows[0]["target"].tolist() == [1., 0.]
    row = rows[1]
    assert row["opt_i"][:, 0].tolist() == [CAST, 0]
    assert row["target"].tolist() == [1., 0.]
    assert row["glo_f"][6] == 1
    assert 3 not in row["tok_i"][:, 0]  # end-of-turn draws are future information
    assert after_basic_land(view, [11], enc.cards).hand == [12]


def test_attack_set_and_block_uses_only_visible_attackers():
    enc = fixture()
    view = View([], [12, 13], [], [], [12], [], [], 20, 20, 5, 5, True, True)
    raw = {"side": "user", "cards_drawn": None, "cards_tutored": None, "creatures_attacked": "12|13"}
    first, second = list(action_rows(view, raw, enc, 1.))
    assert first["opt_i"][:, 0].tolist() == [ATTACK, ATTACK, 6]
    np.testing.assert_allclose(first["target"], [0.5, 0.5, 0])
    assert second["tok_f"][2, 13] == 1
    block = list(action_rows(view, {"side": "oppo", "creatures_attacked": "12", "creatures_blocking": "13",
                                    "creatures_blocked": "12"}, enc, -1.))[0]
    assert block["opt_i"][1, 0] == BLOCK
    assert block["target"].tolist() == [0., 1., 0.]
    assert block["tok_f"][4, 13] == 1
    assert not np.any((block["tok_i"][:, 1] == 1) & (block["tok_i"][:, 2] == 1))
    assert positions([12, 12, 13], [12, 12]) == [0, 1]
    assert positions([12, 13], [12, 12]) is None
