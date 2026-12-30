"""The trainer's --sac-mana and --sac-treasure: off they add nothing, on they name both models' seats, and a library or a
menu that would ignore them is refused.

  python -m pytest organic/test_sac_switches.py
"""
import sys
from argparse import Namespace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_sets  # noqa: E402

pytest.importorskip("torch")   # the trainer needs it, and a cloud clone may not have it
import train_a4  # noqa: E402


OLD = b"c_a_treasure_sac_mana testdata/repro/sac_mana_funds_sorcery "   # words in every engine, also in one without the setting


def switches(tmp_path, monkeypatch, *on, knows=("sac_mana", "sac_treasure"), all_options=True):
    lib = tmp_path / "lib.so"
    lib.write_bytes(OLD + b"".join(b'json:"%s"' % k.encode() for k in knows))
    monkeypatch.setenv("ORGANIC_LIB", str(lib))
    return train_a4.sac_switches(Namespace(all_options=all_options, sac_mana="mana" in on, sac_treasure="treasure" in on))


def test_each_switch_reaches_both_seats_and_off_adds_nothing(tmp_path, monkeypatch):
    assert switches(tmp_path, monkeypatch, knows=(), all_options=False) == {}
    assert switches(tmp_path, monkeypatch, "mana") == {"sac_mana": [True, True]}
    assert switches(tmp_path, monkeypatch, "treasure") == {"sac_treasure": [True, True]}
    assert set(switches(tmp_path, monkeypatch, "mana", "treasure")) == {"sac_mana", "sac_treasure"}


def test_what_would_be_ignored_is_refused(tmp_path, monkeypatch):
    with pytest.raises(SystemExit, match="--sac-mana needs --all-options"):
        switches(tmp_path, monkeypatch, "mana", all_options=False)
    with pytest.raises(SystemExit, match="--sac-treasure: .* does not know sac_treasure"):
        switches(tmp_path, monkeypatch, "treasure", knows=["sac_mana"])
    with pytest.raises(SystemExit, match="--sac-mana: .* does not know sac_mana"):
        switches(tmp_path, monkeypatch, "mana", knows=["sac_treasure"])


def test_a_match_refuses_an_older_library(tmp_path, monkeypatch):
    lib = tmp_path / "lib.so"
    monkeypatch.setenv("ORGANIC_LIB", str(lib))
    monkeypatch.setattr(match_sets.s248, "check_lib", lambda: None)
    monkeypatch.setattr(match_sets, "need_vec", lambda: None)
    lib.write_bytes(OLD + b"PoSeatNanos")
    with pytest.raises(SystemExit, match="lacks .'sac_mana'"):
        match_sets.check_lib({"search": True, "sac_mana": [True, False]})
    lib.write_bytes(OLD + b'PoSeatNanos json:"sac_mana"')
    match_sets.check_lib({"search": True, "sac_mana": [True, False]})


def test_a_bot_file_may_name_them():
    assert match_sets.own({"sac_mana": [True, True], "sac_treasure": True}, "x") == {"sac_mana": True, "sac_treasure": True}
