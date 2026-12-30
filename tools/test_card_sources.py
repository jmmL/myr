"""Unit tests for tools/card_sources.py and the packet's use of it. No network."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_sources as src  # noqa: E402
import card_spec as cs  # noqa: E402

TEST_JAVA = '''public class NethergoyfTest extends CardTestPlayerBase {
    private static final String goyf = "Nethergoyf";

    @Test
    public void testA() {
        // a } in a comment, and "a { in a string"
        addCard(Zone.GRAVEYARD, playerA, goyf);
    }

    @Test(expected = Exception.class)
    public void testB() {
        addCard(Zone.HAND, playerA, "Shock");
    }
}
'''


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(src, "CACHE", tmp_path / "cache")


def test_xmage_own_file_gives_all_methods_another_only_those_using_the_card(tmp_path):
    d = tmp_path / "x" / src.XMAGE_TESTS
    d.mkdir(parents=True)
    (d / "NethergoyfTest.java").write_text(TEST_JAVA)
    (d / "ShockTest.java").write_text(TEST_JAVA.replace("NethergoyfTest", "ShockTest"))
    found = src.xmage_tests(tmp_path / "x", ["Nethergoyf", "Grief"])
    assert found["Grief"] == []
    own, other = found["Nethergoyf"]
    assert [m for m, _ in own["methods"]] == ["testA", "testB"] and own["own"]
    assert [m for m, _ in other["methods"]] == ["testA"]
    assert other["methods"][0][1].rstrip().endswith("}") and "goyf);" in other["methods"][0][1]


def test_scryfall_reads_both_faces_and_rulings():
    def fetch(url, body=None):
        if "collection" in url:
            assert body == {"identifiers": [{"name": "Front"}]}
            return {"data": [{"name": "Front // Back", "card_faces": [{"oracle_text": "a"}, {"oracle_text": "b"}],
                              "keywords": ["Devoid"], "rulings_uri": "u"}]}
        return {"data": [{"published_at": "2024-06-07", "comment": " Yes. "}]}
    got = src.scryfall(["Front // Back"], fetch=fetch, pause=0)["Front // Back"]
    assert got["oracle_text"] == "a\n//\nb" and got["rulings"] == [{"date": "2024-06-07", "text": "Yes."}]
    assert src.scryfall(["Nope"], fetch=lambda url, body=None: {"data": []}, pause=0) == {"Nope": None}


def test_rules_changes_sorts_by_the_batchs_keywords():
    diff = {"changes": [
        {"old": None, "new": {"ruleNumber": "702.200a", "ruleText": "Impending is ..."}},
        {"old": {"ruleNumber": "702.41a", "ruleText": "old"}, "new": {"ruleNumber": "702.41a", "ruleText": "Devoid means."}},
        {"old": {"ruleNumber": "104.1", "ruleText": "x"}, "new": {"ruleNumber": "104.1", "ruleText": "y"}},
    ]}
    bear, rest = src.sort_changes(diff, ["Devoid"])
    assert [(c["rule"], c["state"]) for c in bear] == [("702.200a", "new"), ("702.41a", "changed")]
    assert rest == ["104.1"]


def test_a_source_that_fails_is_said_never_left_empty(tmp_path, monkeypatch):
    def down(*a, **k):
        raise src.SourceError("unreachable")
    for name in ("scryfall", "rules_changes", "xmage_checkout"):
        monkeypatch.setattr(src, name, down)
    out = cs.fetch_outside(tmp_path, ["Grief"], {"Grief": None}, set_code="MH3")
    assert len(out["failed"]) == 4
    md = cs.format_packet_md(cs.build_packet(tmp_path, ["Grief"], top_root=tmp_path, outside=out), out)
    assert md.count("**NOT FETCHED**") == 4
    assert "none published" not in md and "none use this card" not in md


def test_an_absence_and_a_broken_entry_are_asked_again(tmp_path):
    answers = [{"data": []}, {"data": []}]
    for _ in range(2):
        assert src.scryfall(["New Card"], fetch=lambda u, b=None: answers.pop(), pause=0) == {"New Card": None}
    assert not answers
    src.CACHE.mkdir(parents=True, exist_ok=True)
    (src.CACHE / "cr_diff_MH3.json").write_text('{"half')
    assert src.rules_changes("mh3", fetch=lambda u: {"changes": []}) == {"changes": []}


def test_unknown_keywords_leave_no_change_out():
    diff = {"changes": [{"old": {"ruleNumber": "702.119a", "ruleText": "a"}, "new": {"ruleNumber": "702.119a", "ruleText": "Emerge"}}]}
    assert [c["rule"] for c in src.sort_changes(diff, None)[0]] == ["702.119a"]
    assert src.sort_changes(diff, [])[0] == []


def test_split_cards_are_searched_by_both_halves(tmp_path):
    d = tmp_path / "x" / src.XMAGE_TESTS
    d.mkdir(parents=True)
    (d / "OtherTest.java").write_text(TEST_JAVA.replace('"Nethergoyf"', '"Life // Death"'))
    assert src.xmage_tests(tmp_path / "x", ["Life // Death"])["Life // Death"]
