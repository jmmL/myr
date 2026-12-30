"""Unit tests for tools/card_spec.py (no network, no real .cards required)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import card_spec as cs  # noqa: E402


def test_load_rulings_mtgjson(tmp_path):
    mtgjson = tmp_path / "atomic.json"
    mtgjson.write_text(json.dumps({
        "data": {
            "Emissary of Soulfire": [
                {"rulings": [{"date": "2024-06-07", "text": "Each exalted counter is a separate instance."}]},
                {"rulings": [{"date": "2024-06-07", "text": "Each exalted counter is a separate instance."}]},
            ]
        }
    }))
    r = cs.load_rulings(mtgjson)
    assert len(r["emissary of soulfire"]) == 1
    assert "separate instance" in r["emissary of soulfire"][0]["text"]


def test_build_packet_collects_script_claims_scenarios_and_canon(tmp_path):
    gorge = tmp_path / "gorge"
    top = tmp_path / "top"
    (gorge / ".cards/cardsfolder/g").mkdir(parents=True)
    (gorge / ".cards/cardsfolder/g/grist_voracious_larva.txt").write_text(
        "Name:Grist, Voracious Larva\nOracle:Whenever Grist enters from your graveyard, create a token.\n"
    )
    (gorge / "engine/cards").mkdir(parents=True)
    (gorge / "engine/cards/canon_misstated.go").write_text('var m = map[string]int{"Grist, Voracious Larva": 1}\n')
    (top / "tools/preme").mkdir(parents=True)
    (top / "tools/preme/claims.json").write_text(json.dumps({
        "claims": [{
            "id": "grist-own-yard",
            "card": "Grist, Voracious Larva",
            "mechanic": "etb-from-graveyard",
            "claim": "Only your graveyard triggers.",
            "rules": {"cr": ["404.2"]},
            "assertions": [{"id": "a1", "issue": "open bug"}],
        }]
    }))
    (top / "tools/argentum/scenarios").mkdir(parents=True)
    (top / "tools/argentum/scenarios/grist.json").write_text(json.dumps({
        "card": "Grist, Voracious Larva",
        "scenarios": [{"name": "s1"}, {"name": "s2"}],
    }))
    rulings = tmp_path / "r.json"
    rulings.write_text(json.dumps({"Grist, Voracious Larva": ["Must enter from your graveyard."]}))

    items = cs.build_packet(gorge, ["Grist, Voracious Larva"], rulings_path=rulings, top_root=top)
    assert len(items) == 1
    it = items[0]
    assert it["forge_script"] == ".cards/cardsfolder/g/grist_voracious_larva.txt"
    assert any("canon_misstated.go" in n for n in it["canon_notes"])
    assert len(it["rulings"]) == 1
    assert it["claims"][0]["open_issues"] == ["a1"]
    assert it["scenarios"] == [{"source": "argentum", "path": "tools/argentum/scenarios/grist.json", "count": 2}]

    md = cs.format_packet_md(items)
    assert "## Grist, Voracious Larva" in md
    assert "never commit Forge scripts" in md
    assert "`grist-own-yard`" in md


def test_audit_diff_detects_all_rules_and_strict_mode():
    name_status = "\n".join([
        "A\tdirac/manifest/ExtOp/ExtCustomOne",
        "A\tdirac/manifest/TrigFlags6/Tf6Twice",
        "M\tdirac/kgen/lower_openingreveal.go",
        "M\tdirac/kgen/lower_hexproofability.go",
        "M\tengine/cards/canon_misstated.go",
        "M\tdirac/gen.go",
    ])
    diff_text = "\n".join([
        "+++ b/dirac/kgen/lower_openingreveal.go",
        "@@ -1,0 +10,2 @@",
        '+if !strings.Contains(strings.ToLower(rp.str("SpellDescription")), "opening hand") {',
        "+++ b/engine/cards/canon_misstated.go",
        "@@ -1,0 +12,1 @@",
        '+\t"Grist, Voracious Larva": rewrites(',
        "+++ b/dirac/gen.go",
        "@@ -1,0 +20,1 @@",
        "+\trsvN = max(0, 80 - foo)",
        "+++ b/dirac/kgen/lower_hexproofability.go",
        "@@ -1,0 +18,1 @@",
        "+// The kernel plays no card that lets a player ignore hexproof.",
    ])

    warn_findings = cs.audit_diff_text(diff_text, name_status, strict=False)
    rules = {f["rule"] for f in warn_findings}
    assert rules == {
        "manifest-accretion",
        "spell-description-match",
        "card-name-rewrite",
    }
    assert all(f["severity"] == "warn" for f in warn_findings)

    strict_findings = cs.audit_diff_text(diff_text, name_status, strict=True)
    err_rules = {f["rule"] for f in strict_findings if f["severity"] == "error"}
    assert err_rules == {"spell-description-match"}  # a comment's wording is worth a look, never a failure


def test_audit_naming_the_text_is_not_matching_it():
    diff_text = "\n".join([
        "+++ b/dirac/kgen/lower_vote.go",
        "@@ -1,0 +33,2 @@",
        '+\t\tcase k == "StackDescription", k == "SpellDescription", k == "SubAbility":',
        '+\tif rp.str("SpellDescription") == "" {',
        '+\tif x.Params["SpellDescription"] == "Draw a card." {',
    ])
    found = cs.audit_diff_text(diff_text, "M\tdirac/kgen/lower_vote.go", strict=True)
    assert [(f["rule"], f["line"]) for f in found] == [("spell-description-match", 35)]


def test_stand_ins_need_an_entry(tmp_path):
    d = tmp_path / "gorge/dirac/kgen"
    d.mkdir(parents=True)
    (d / "a.go").write_text("// The kernel plays no card that lets a player ignore hexproof.\n"
                            "// an over-approximation of the offer, which is sound\n"
                            'x := 1 // never approximated\n')
    (d / "a_test.go").write_text("// no pool card does this\n")
    found = cs.stand_ins(tmp_path / "gorge")
    assert [(f, n) for f, n, _ in found] == [("dirac/kgen/a.go", 1)]
    assert [f["rule"] for f in cs.unregistered(found, {})] == ["unregistered-approximation"]
    reg = tmp_path / "reg.tsv"
    reg.write_text(f"# comment\n{found[0][0]}\t{found[0][2]}\tno card ignores hexproof\n")
    assert cs.unregistered(found, cs.load_register(reg)) == []
    reg.write_text("dirac/kgen/a.go\tonly two fields\n")
    with pytest.raises(ValueError):
        cs.load_register(reg)


def test_the_committed_register_reads():
    assert cs.load_register()


def test_audit_one_card_code():
    status = "A\tdirac/kgen/lower_one.go\nA\tdirac/kgen/lower_two.go"
    diff = "\n".join([
        "+++ b/dirac/kgen/lower_one.go", "@@ -0,0 +1,1 @@", "+// Wheel of Potential.",
        "+++ b/dirac/kgen/lower_two.go", "@@ -0,0 +1,2 @@", "+// Wheel of Potential and", "+// Arena of Glory.",
    ])
    found = cs.audit_diff_text(diff, status, names={"Wheel of Potential", "Arena of Glory"})
    assert [(f["rule"], f["file"]) for f in found] == [("one-card-code", "dirac/kgen/lower_one.go")]


def test_audit_borrowed_bits():
    bad = ["const usedTwiceBit Obj = 1 << 15", "\t\tr.host |= usedTwiceBit", "\treturn host | Obj(s.objVer(host-1)&0x3F)<<9"]
    fine = ["const kwFlags Flags = 1 << 3", "\ta.Trig.Flags6 |= kop.Tf6Twice", "\th = hmix(h, uint64(a.x(y))<<16)", "\tn := 1 << bits"]
    for line in bad + fine:
        diff = "+++ b/dirac/a.go\n@@ -0,0 +1,1 @@\n+" + line
        assert bool(cs.audit_diff_text(diff, "M\tdirac/a.go")) == (line in bad), line


def test_audit_english_text_beyond_spell_description():
    diff = "\n".join([
        "+++ b/engine/rules/a.go", "@@ -0,0 +1,3 @@",
        '+if strings.Contains(sa.Params["TriggerDescription"], "dies") {',
        '+if a.Params["Description"] == "" {',
        '+// strings.Contains(sa.Params["Oracle"], "x")',
    ])
    assert [(f["rule"], f["line"], f["severity"]) for f in cs.audit_diff_text(diff, "M\tengine/rules/a.go", strict=True)] == [
        ("english-text-match", 1, "warn")]


def test_audit_exact_param_count():
    name_status = "\n".join([
        "M\tdirac/kgen/lower_delayedsacenergy.go",
        "M\tdirac/kgen/lower_hexproofability.go",
    ])
    diff_text = "\n".join([
        "+++ b/dirac/kgen/lower_delayedsacenergy.go",
        "@@ -1,0 +17,1 @@",
        "+\tif exec == nil || len(exec.Params) != 4 {",
        "+++ b/dirac/kgen/lower_hexproofability.go",
        "@@ -1,0 +20,1 @@",
        "+// lower_canthavekw.go refuses CantHaveKeyword$ Hexproof (ignore hexproof comment is fine)",
    ])
    findings = cs.audit_diff_text(diff_text, name_status, strict=True)
    assert [(f["rule"], f["file"], f["severity"]) for f in findings] == [
        ("exact-param-count", "dirac/kgen/lower_delayedsacenergy.go", "warn"),
    ]


def test_audit_repo_worktree_uses_single_rev(monkeypatch):
    seen = []

    def fake_git(_gorge, *args):
        seen.append(args)
        return ""

    monkeypatch.setattr(cs, "_git", fake_git)
    assert cs.audit_repo(Path("/nowhere"), base="abc123", head=None, strict=True) == []
    assert seen == [
        ("diff", "--relative", "--name-status", "abc123"),
        ("diff", "--relative", "-U0", "abc123"),
        ("ls-files", "--others", "--exclude-standard"),
    ]
    seen.clear()
    assert cs.audit_repo(Path("/nowhere"), base="abc123", head="WORKTREE", strict=True) == []
    assert seen == [
        ("diff", "--relative", "--name-status", "abc123"),
        ("diff", "--relative", "-U0", "abc123"),
        ("ls-files", "--others", "--exclude-standard"),
    ]


def test_audit_ignores_comments_and_moved_lines():
    line = 'if strings.Contains(rp.str("SpellDescription"), "x") {'
    diff = "\n".join(["+++ b/dirac/kgen/a.go", "@@ -3 +9,2 @@", "-\t" + line, "+\t\t" + line, "+// not strings.Contains(rp.str(\"SpellDescription\"), \"y\")"])
    assert cs.audit_diff_text(diff, "M\tdirac/kgen/a.go", strict=True) == []


def test_rulings_find_either_face_and_refuse_a_file_they_cannot_read(tmp_path):
    f = tmp_path / "r.json"
    f.write_text(json.dumps({"data": {"Front // Back": [{"rulings": [{"date": "2024-06-07", "text": "A."}]}, {"rulings": [{"date": "2024-06-07", "text": "A."}]}]}}))
    r = cs.load_rulings(f)
    assert r["front"] == r["back"] == [{"date": "2024-06-07", "text": "A."}]
    f.write_text(json.dumps([{"oracle_id": "x", "comment": "A."}]))
    with pytest.raises(ValueError):
        cs.load_rulings(f)


def test_canon_marker_kept_in_a_variable(tmp_path):
    d = tmp_path / "engine/cards"
    d.mkdir(parents=True)
    (d / "canon_upstream.go").write_text('var upstreamMarkers = [...][]byte{\n\t[]byte("A"),\n\tnamed,\n}\nvar named = []byte("Targeted & TargetedOwner")\n')
    assert cs._canon_hits(tmp_path, "Reflector Mage", "x Targeted & TargetedOwner") == ["engine/cards/canon_upstream.go markers present: Targeted & TargetedOwner"]


def test_audit_reads_files_git_has_not_been_told_about(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "base")
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine/new.go").write_text('if sa.ParamStr(cards.PKSpellDescription) == "x" {\n')
    assert [f["rule"] for f in cs.audit_repo(tmp_path, base="HEAD", head=None)] == ["english-text-match"]


def test_a_stand_in_split_over_two_lines_is_found(tmp_path):
    d = tmp_path / "engine"
    d.mkdir()
    (d / "a.go").write_text("// scoped to a land play. Known\n// approximation: any zone\n")
    assert [(f, n) for f, n, _ in cs.stand_ins(tmp_path)] == [("engine/a.go", 1)]
