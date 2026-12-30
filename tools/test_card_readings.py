"""Unit tests for tools/card_readings.py, on cut-down readings. No network."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_readings as cr  # noqa: E402

YOU = {"args": {"kind": "AbilityController"}, "kind": "One"}
OGRAM_YOURS = [{"kind": "Triggered", "args": {"filter": {"Players": {}}, "from": {"players": YOU, "zone": "Graveyard"}}}]
MTGISH_YOURS = [{"_Rule": "TriggerI", "args": [{"_Permanents": "EnteredFromPlayersGraveyard", "args": {"_Player": "You"}}]}]
BOTH = {"oracle-grammar": OGRAM_YOURS, "mtgish": MTGISH_YOURS}
GRIST = ("T:Mode$ ChangesZone | Origin$ Graveyard | Destination$ Battlefield | ValidCard$ Card.Self,Creature.YouCtrl\n"
         "SVar:DB:DB$ PutCounter | ConditionPresent$ Card.Black | ConditionCompare$ EQ1\n")


def rules(script, readings):
    return [r for r, _ in cr.check_script(script, readings)]


def test_both_upstream_errors_in_grist_are_found():
    assert rules(GRIST, BOTH) == ["owner", "count"]
    fixed = GRIST.replace("Card.Self,Creature.YouCtrl", "Card.Self+YouOwn,Creature.YouCtrl+YouOwn").replace("EQ1", "GE1")
    assert rules(fixed, BOTH) == []


def test_owner_needs_every_reader_to_say_yours():
    any_graveyard = {"oracle-grammar": [{"players": {"kind": "All"}, "zone": "Graveyard"}], "mtgish": MTGISH_YOURS}
    assert "owner" not in rules(GRIST, any_graveyard)
    assert "owner" not in rules("A:AB$ ChangeZone | Origin$ Graveyard | ValidTgts$ Card | TargetsWithDefinedController$ You\n", BOTH)


def test_count_accepts_an_equality_in_either_reading():
    assert "count" not in rules(GRIST, {"mtgish": [{"_Comparison": "EqualTo"}]})


def test_emerge_restriction():
    mtgish = {"mtgish": [{"_Rule": "EmergeFromArtifact"}]}
    assert rules("K:Emerge:5 B B:Artifact\n", mtgish) == []
    assert rules("K:Emerge:5 B B\n", mtgish) == ["emerge"]
    assert rules("K:Emerge:6 R R\n", {"mtgish": [{"_Rule": "Emerge"}]}) == []
    assert rules("K:Flying\n", {"mtgish": [{"_Rule": "Emerge"}]}) == ["emerge"]
    assert cr.emerge_from("oracle-grammar", [{"kind": "Keyword", "args": {"kind": "Emerge"}}]) == {"Creature"}
    assert cr.emerge_from("oracle-grammar", [{"kind": {"Object": 1}}]) is None


def test_trigger_zone_no_reader_mentions():
    line = "T:Mode$ ChangesZone | Origin$ Exile | Destination$ Battlefield | ValidCard$ Card.Self\n"
    assert rules(line, {"mtgish": [{"_Trigger": "WhenAPermanentEntersTheBattlefield"}]}) == ["trigger-zone"]
    assert rules(line, {"mtgish": [{"_Trigger": "WhenACardEntersFromExile"}]}) == []
    dies = "T:Mode$ ChangesZone | Origin$ Battlefield | Destination$ Graveyard | ValidCard$ Card.Self\n"
    assert rules(dies, {"mtgish": [{"_Trigger": "WhenACreatureDies"}]}) == []


def test_a_card_no_reader_has_is_not_passed():
    out = cr.format_results([{"card": "X", "findings": [], "unchecked": list(cr.READERS), "script": True},
                             {"card": "Y", "findings": [], "unchecked": [], "script": False}])
    assert "X: NOT CHECKED" in out and "Y: NOT CHECKED" in out


def test_each_face_is_checked_against_its_own_reading(monkeypatch):
    script = "Name:Front\nOracle:x\nALTERNATE\nName:Back\n" + GRIST
    seen = []

    def load(gorge, names, fetch=True):
        seen.extend(names)
        return {"mtgish": {"Front": [], "Back": MTGISH_YOURS}, "oracle-grammar": {"Back": OGRAM_YOURS}}
    monkeypatch.setattr(cr, "load", load)
    out, = cr.check_cards("g", {"Front // Back": script})
    assert seen == ["Front", "Back"]
    assert [f["rule"] for f in out["findings"]] == ["owner", "count"] and out["findings"][0]["message"].startswith("Back: ")
    assert out["unchecked"] == ["oracle-grammar for Front"] and out["checked"]
