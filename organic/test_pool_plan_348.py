"""Exp 348: shares of self-play and frozen-opponent games that cannot be played stop at the start (pool_plan_fault)."""
from train_a4 import pool_plan_fault


def plan(slots, games, share, share2):
    g_pool = int(round(slots * share))
    cap_self = max(1, int(round(games * (1 - share)))) if slots - g_pool else 0
    return pool_plan_fault(slots, games, g_pool, cap_self, share2)


def test_used_settings_pass():
    for slots, games, share, share2 in [(128, 500, 1, .5), (128, 500, 0, .5), (128, 500, 0, 0), (128, 500, .5, .5),
                                        (64, 60, .3, .25), (16, 60, .05, 0), (1, 1, 0, 0)]:
        assert plan(slots, games, share, share2) == ""


def test_no_slot_or_games_nobody_plays_stops():
    for slots, games, share, share2 in [(16, 60, .05, .5), (40, 60, .1, .9), (64, 500, .02, .5), (128, 500, .02, .9),
                                        (16, 200, .8, .9), (16, 60, .02, .5), (16, 60, .02, 0)]:
        assert plan(slots, games, share, share2)
