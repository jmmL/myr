"""Unit tests for the choosing done by tools/engine_try.py. No engine needed."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine_try as et  # noqa: E402


def test_tests_of_changed_files_and_their_neighbours(tmp_path):
    d = tmp_path / "engine/rules"
    d.mkdir(parents=True)
    (d / "a_test.go").write_text("func TestA(t *testing.T) {}\nfunc helper() {}\nfunc BenchmarkA(b *testing.B) {}\n")
    (d / "b_test.go").write_text("func TestB(t *testing.T) {}\n")
    got = et.tests_to_run(tmp_path, ["engine/rules/a.go", "engine/rules/b_test.go", "engine/rules/lonely.go", "docs/x.md"])
    assert got == {"./engine/rules": {"TestA", "TestB"}}


def test_touched_cards_are_whole_names():
    known = {"Arena of Glory", "Orim's Chant", "Time Spiral"}
    text = "// Orim's Chant\n// the arena of glory\nRealTime Spiral\n// Time Spirals"
    assert et.touched_cards(text, known, ["Grief"]) == {"Orim's Chant", "Grief"}


def test_a_one_word_name_counts_only_in_quotes():
    known = {"Reason", "Fear", "Fury"}
    assert et.touched_cards('// Reason: none\ndeck := "Fear", "p0:Fury"', known) == {"Fear", "Fury"}


def test_only_the_touched_cards_scenarios_are_copied(tmp_path):
    top = tmp_path / "top"
    d = top / "tools/argentum/scenarios"
    d.mkdir(parents=True)
    for card in ("Grief", "Fury"):
        (d / f"{card}.json").write_text(json.dumps({"card": card, "scenarios": [{"name": "s"}]}))
    assert et.card_scenarios({"Grief"}, tmp_path / "out", top=top) == 1
    assert [p.name for p in (tmp_path / "out").rglob("*.json")] == ["Grief.json"]


def test_a_scenario_fails_on_gorge_or_on_disagreement():
    rows = {"a": {"verdict": "agree"}, "b": {"verdict": "dirac-diverges", "detail": "life"},
            "c": {"verdict": "agree", "gorge_orig_fails": ["after step 0: x"]}}
    assert et.scenario_failures(rows) == ["b: dirac-diverges | life", "c: agree | after step 0: x"]
    assert et.scenario_failures(rows) == ["b: dirac-diverges | life", "c: agree | after step 0: x"]


def test_scenario_files_of_the_same_name_are_all_kept(tmp_path):
    top = tmp_path / "top"
    for sub in ("a", "b"):
        d = top / "tools/argentum/scenarios" / sub
        d.mkdir(parents=True)
        (d / "grief.json").write_text(json.dumps({"card": "Grief", "scenarios": [{"name": sub}]}))
    assert et.card_scenarios({"Grief"}, tmp_path / "out", top=top) == 2
    assert len(list((tmp_path / "out").rglob("*.json"))) == 2


def test_changed_files_with_no_test_are_listed(tmp_path):
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine/a_test.go").write_text("")
    assert et.untested(tmp_path, ["engine/a.go", "engine/b.go", "engine/a_test.go", "x.md"]) == ["engine/b.go"]


def test_tests_are_dealt_heaviest_first():
    cost = {"a": 9, "b": 5, "c": 4, "d": 1}
    assert et.deal(cost, cost.get, 2) == [["a", "d"], ["b", "c"]]
    assert et.deal(["a"], cost.get, 4) == [["a"]]


def known(tmp_path, monkeypatch):
    monkeypatch.setattr(et, "KNOWN", tmp_path)
    k = et.Known(tmp_path, "c" * 40)
    monkeypatch.setattr(k, "checkout", lambda: tmp_path)
    return k


def test_a_failure_is_old_only_if_the_base_says_the_same(tmp_path, monkeypatch):
    k = known(tmp_path, monkeypatch)
    base = {"p Same": "x", "p Other": "y", "p Passes": None}
    new, old = k.split({"p Same": "x", "p Other": "z", "p Passes": "x"}, lambda tree, keys: {n: base[n] for n in keys})
    assert [n for n, *_ in old] == ["p Same"]
    assert sorted(n for n, *_ in new) == ["p Other", "p Passes"]


def test_the_base_is_asked_once(tmp_path, monkeypatch):
    k = known(tmp_path, monkeypatch)
    k.split({"p A": "x"}, lambda tree, keys: {"p A": "x"})
    new, old = k.split({"p A": "x"}, lambda tree, keys: 1 / 0)
    assert not new and len(old) == 1


def test_recordings_are_picked_by_card_and_kept_within_the_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(et, "REPLAY_BUDGET", 1)
    recs = [("other", {"Grief", "Fury"}, {"T/other"}), ("grief_dies", {"Grief"}, {"T/grief_dies"}),
            ("third", {"Grief"}, {"T/third"}), ("bare", {"Grief"}, set()), ("not_it", {"Fury"}, {"T/not_it"})]
    chosen, played, left, bare = et.pick_recordings(tmp_path, recs, {"Grief"})
    assert "T/grief_dies" in chosen and "T/not_it" not in chosen
    assert (len(chosen), played, left, bare) == (2, 2, 1, 1)


def test_a_board_file_says_what_it_is(tmp_path):
    for name, doc, kind in (("a.json", {"scenarios": [1]}, "scenario"), ("b.json", {"scenarios": [1], "refused": {}}, "refused"),
                            ("c.json", {"probes": [1]}, "offer"), ("d.repro.json", {}, "recording")):
        (tmp_path / name).write_text(json.dumps(doc))
        assert et.kind_of(tmp_path / name) == kind


def test_the_standing_list_names_what_an_engine_lacks(tmp_path):
    (tmp_path / "dirac").mkdir()
    (tmp_path / "dirac/a_test.go").write_text("func TestA(t *testing.T) {}\n")
    f = tmp_path / "always.txt"
    f.write_text("# comment\n./dirac TestA  # a fault\n./dirac TestGone\n./no TestB\n")
    assert et.standing_tests(tmp_path, f) == ({"./dirac": {"TestA"}}, ["./dirac TestGone", "./no TestB"])


def test_what_the_base_could_not_answer_stays_new_and_is_not_kept(tmp_path, monkeypatch):
    k = known(tmp_path, monkeypatch)
    new, old = k.split({"p A": "x"}, lambda tree, keys: {})
    assert new == [("p A", "x", "could not be tried on the base")] and not old and k.get("p A") is None


def test_the_order_of_the_players_in_a_message_does_not_matter():
    assert et.same("p0 life | p1 life", "p1 life | p0 life")
    assert et.same("gorge: fail: p0 life | fail: p1 life | outcome: x", "gorge: fail: p1 life | fail: p0 life | outcome: x")
    assert not et.same("p0 life", "p1 life") and not et.same(None, None) and not et.same(et.NO_MESSAGE, et.NO_MESSAGE)


def test_only_boards_written_anew_count_as_the_changes_own():
    before = json.dumps({"scenarios": [{"name": "a", "x": 1}, {"name": "b"}]})
    after = json.dumps({"scenarios": [{"name": "a", "x": 2}, {"name": "b"}, {"name": "c"}]})
    assert et.changed_boards(after, before) == {"a", "c"} and et.changed_boards(after, None) == {"a", "b", "c"}
    mine = {("offers", "f.json#a")}
    assert et.is_own("offers", "f.json#a wants Fury", mine) and not et.is_own("offers", "f.json#ab", mine) and not et.is_own("scenarios", "f.json#a", mine)


def test_a_board_that_checks_nothing_is_known_by_its_parts():
    assert et.checks_nothing({"expect": [], "steps": [{"op": "resolve"}]})
    assert not et.checks_nothing({"expect": [], "steps": [{"op": "activate", "answers": [{"pick": []}]}]})


def test_a_replay_is_clean_only_if_it_reached_its_end(tmp_path):
    for text, clean in (("repro: no divergence in 9 decisions", True), ('repro: no divergence in 9 decisions\\nrepro: stall "decisions" (unmodelled=false)', True),
                        ('repro: no divergence in 9 decisions\\nrepro: stall "skipped" (unmodelled=false)', False), ("", False)):
        (tmp_path / "kfuzz").write_text(f"#!/bin/sh\nprintf '{text}\\n'\n")
        (tmp_path / "kfuzz").chmod(0o755)
        assert (et.replay(tmp_path, tmp_path, "x", []) == (None, None)) == clean


def test_an_answer_in_an_older_format_is_not_used(tmp_path, monkeypatch):
    k = known(tmp_path, monkeypatch)
    k.put("p A", "x")
    d = json.loads(k.path("p A").read_text())
    k.path("p A").write_text(json.dumps(d | {"format": 1}))
    assert k.get("p A") is None


def test_offer_failures_are_found_under_any_name():
    probes = ["0__a b.json#x", "0__a b.json#x: y", "0__c.json#z"]
    text = "FAIL  0__a b.json#x: y: wants Grief\nFAIL  0__a b.json#x: y: wants Fury\nERROR 0__c.json#z: no card\nofferprobe: 3 probes, 2 not as the card says\n"
    assert et.offer_failures(text, probes) == {"0__a b.json#x: y": ["wants Grief", "wants Fury"], "0__c.json#z": ["no card"]}
    with pytest.raises(et.Stop):
        et.offer_failures("FAIL  other: x", probes)


def test_two_boards_of_one_name_are_refused(tmp_path):
    with pytest.raises(et.Stop):
        et.unique(tmp_path, ["a", "b", "a"])


def test_a_board_the_change_adds_must_pass_outright():
    rows = [{"case": f"suite/{c}", "outcome": o, "gorge": "", "gorge_audit": "", "detail": ""}
            for c, o in (("new.json#a", "fails"), ("old.json#b", "refuses"), ("old.json#c", "harness"), ("old.json#d", "pass"), ("old.json#e", "harness"))]
    before = {"suite/old.json#b": "pass", "suite/old.json#c": "harness", "suite/old.json#e": "harness"}
    own, other = et.suite_failures(rows, before, {"suite/new.json#a", "suite/old.json#e"})
    assert list(own) == ["rules scenario suite/new.json#a", "rules scenario suite/old.json#e"] and list(other) == ["rules scenario suite/old.json#b"]


def test_a_printed_line_does_not_cut_a_message_short():
    out = "=== RUN   TestA\n    a_test.go:3: first\nprinted\n    a_test.go:4: second (0.31s)\n--- FAIL: TestA (0.40s)\n=== RUN   TestB\n--- SKIP: TestB (0.00s)\n"
    assert et.read_tests(out) == {"TestA": ("FAIL", "a_test.go:3: first\na_test.go:4: second "), "TestB": ("SKIP", "")}


def fake_package(tmp_path, monkeypatch, script):
    """A tree whose test binary is a shell script."""
    (tmp_path / "p").mkdir()
    (tmp_path / "p/a_test.go").write_text("func TestA(t *testing.T) {}\n")
    (tmp_path / "p/b_test.go").write_text("//go:build slow\n\nfunc TestB(t *testing.T) {}\n")
    exe = tmp_path / "p.test"
    exe.write_text("#!/bin/sh\n" + script)
    exe.chmod(0o755)
    monkeypatch.setattr(et, "test_binary", lambda tree, pkg, trim=None: exe)
    monkeypatch.setattr(et, "bins_for", lambda tree: tmp_path)
    monkeypatch.setattr(et, "seconds_table", lambda tree: {})
    monkeypatch.setattr(et, "NOTES", [])


LIST = 'case "$1" in -test.list) echo TestA; exit 0;; esac\n'


def test_a_binary_that_dies_at_its_start_is_no_pass(tmp_path, monkeypatch):
    fake_package(tmp_path, monkeypatch, "echo panic: x; exit 2\n")
    n, _, broken, _ = et.run_tests(tmp_path, "p")
    assert n == 0 and "can't even be listed" in broken[0]


def test_tests_that_are_not_built_do_not_count_as_run(tmp_path, monkeypatch):
    fake_package(tmp_path, monkeypatch, LIST + "echo '--- PASS: TestA (0.00s)'\n")
    n, failed, broken, _ = et.run_tests(tmp_path, "p", ["TestA", "TestB", "TestGone"])
    assert (n, failed) == (1, {}) and broken == ["p: no such test in the built package: TestGone"] and "TestB" in et.NOTES[0]


def test_a_pattern_that_matches_nothing_is_no_pass(tmp_path, monkeypatch):
    fake_package(tmp_path, monkeypatch, "exit 0\n")
    assert "no test matches" in et.run_tests(tmp_path, "p", regex="Tset")[2][0]


def test_a_crash_half_way_is_broken_even_beside_a_failure(tmp_path, monkeypatch):
    fake_package(tmp_path, monkeypatch, LIST + "echo '--- FAIL: TestA (0.00s)'; echo 'panic: x'; exit 2\n")
    assert "crashed" in et.run_tests(tmp_path, "p")[2][0]


def test_a_package_whose_tests_all_need_a_tag_is_noted_not_fatal(tmp_path, monkeypatch):
    fake_package(tmp_path, monkeypatch, "")
    monkeypatch.setattr(et, "test_binary", lambda tree, pkg, trim=None: None)
    assert et.run_tests(tmp_path, "p", ["TestB"]) == (0, {}, [], {}) and "TestB" in et.NOTES[0]
    assert et.run_tests(tmp_path, "p", ["TestA"])[2] == ["p: no such test in the built package: TestA"]


FILES = {
    "a_test.go": "package p\nfunc TestA(t *testing.T) { board(t).step(); _ = low }\n",
    "helpers_test.go": "package p\nfunc board(t *testing.T) rig { return rig{} }\n",
    "rig_test.go": "package p\ntype (\n\trig struct{}\n)\nconst (\n\thigh, low = 1, 2\n)\n",
    "step_test.go": "package p\nfunc (r rig) step() { deep() }\nvar x, deepest = 1, 2\nfunc deep() {}\n",
    "verify_test.go": "package p\nfunc init() { checkEverything = true }\n",
    "main_test.go": "package p\nfunc TestMain(m *testing.M) {}\n",
    "other_test.go": "package p\nfunc TestOther(t *testing.T) { board(t) }\nfunc spare() {}\n",
}


def test_one_test_brings_its_helpers_and_what_changes_every_test():
    assert et.needed_files(FILES, ["a_test.go"]) == set(FILES) - {"other_test.go"}


def test_names_in_lists_and_groups_and_methods_are_seen():
    assert et.declared(FILES["rig_test.go"]) == {"rig", "high", "low"}
    assert et.declared(FILES["step_test.go"]) == {"step", "x", "deepest", "deep"}


def test_a_run_pattern_picks_files_as_go_does():
    assert et.files_with(FILES, "^TestA$") == {"a_test.go"}
    assert et.files_with(FILES, "TestOther/some|name") == {"other_test.go"}
    assert et.files_with(FILES, "^(TestA|TestOther)$/x") == {"a_test.go", "other_test.go"}
    assert et.files_with(FILES, "TestNone") == set()


def test_only_a_name_in_a_left_out_file_asks_for_the_full_build():
    assert et.hidden_name("./a_test.go:3:2: undefined: spare", FILES, ["other_test.go"]) == "spare"
    assert et.hidden_name("./a.go:3:2: undefined: typo", FILES, ["other_test.go"]) is None
    assert et.hidden_name("x.go:1: s.spare undefined (type rig has no field or method spare)", FILES, ["other_test.go"]) == "spare"


def fake_go(tmp_path, monkeypatch, body):
    """An engine with the package p of FILES, and a go command that runs body."""
    for f, text in FILES.items():
        (tmp_path / "g/p").mkdir(parents=True, exist_ok=True)
        (tmp_path / "g/p" / f).write_text(text)
    (tmp_path / "g/dirac").mkdir()
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/go").write_text(f"#!/bin/sh\necho \"$@\" >> {tmp_path}/calls\n{body}\n")
    (tmp_path / "bin/go").chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "bin"), prepend=":")
    monkeypatch.setattr(et, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(et, "scripts_ref", lambda tree: "ref")
    return str(tmp_path / "g"), lambda: (tmp_path / "calls").read_text().splitlines()


def test_a_run_of_no_test_is_no_pass(tmp_path, monkeypatch):
    g, _ = fake_go(tmp_path, monkeypatch, "echo 'ok p 0.1s [no tests to run]'")
    assert et.main(["test", g, "./p", "-run", "TestA/nothing"]) == 1
    assert et.main(["test", g, "./p", "-run", "TestNone"]) == 2
    assert et.main(["test", g, "./p", "-v"]) == 2


def test_a_missed_helper_is_built_with_all_files_and_a_typo_is_not(tmp_path, monkeypatch):
    g, calls = fake_go(tmp_path, monkeypatch, "case \"$*\" in *-overlay*) echo 'p/a.go:1:1: undefined: spare'; echo 'FAIL p [build failed]'; exit 1;; esac; echo ok")
    assert et.main(["test", g, "./p", "-run", "TestA", "-v"]) == 0
    assert ["-overlay" in c for c in calls()] == [True, False] and all(c.endswith("./p -run TestA -v") for c in calls())
    (tmp_path / "bin/go").write_text((tmp_path / "bin/go").read_text().replace("spare", "typo"))
    assert et.main(["test", g, "./p", "-run", "TestA"]) == 1
    assert len(calls()) == 3


def test_a_pattern_go_reads_otherwise_is_refused(tmp_path, monkeypatch):
    g, calls = fake_go(tmp_path, monkeypatch, "echo ok")
    for flags in (["-run", "TestA", "-run", "TestOther"], ["-run", "^Test[[:upper:]]$"], ["-run", "TestA", "-test.run=TestOther"], ["-run", r"\\QTestA\\E"], ["-run", "TestA", "-list", "x"]):
        assert et.main(["test", g, "./p", *flags]) == 2
    assert not (tmp_path / "calls").exists()
    assert et.files_with(FILES, "^TestA$/x[)]|^TestOther$/y") == {"a_test.go", "other_test.go"}


def test_a_space_is_read_as_go_reads_it_and_json_hides_nothing(tmp_path, monkeypatch):
    assert et.files_with({"b_test.go": "func TestB_C(t *testing.T) {}"}, "^TestB C$/x#01") == {"b_test.go"}
    g, _ = fake_go(tmp_path, monkeypatch, """echo '{"Output":"ok  p 0.1s [no tests to run]\\\\n"}'""")
    assert et.main(["test", g, "./p", "-run", "TestA", "-json"]) == 1


def test_kfuzz_is_built_run_with_its_flags_and_its_exit_code_kept(tmp_path, monkeypatch, capfd):
    program = "#!/bin/sh\\necho played $*\\n[ -e tables ] || { echo no tables: run make dirac-tables; exit 1; } >&2\\nexit 3\\n"
    g, calls = fake_go(tmp_path, monkeypatch, f"""while [ "$1" != -o ]; do shift; done; printf '{program}' > "$2"; chmod +x "$2" """)
    (tmp_path / "g/go.mod").write_text("module example.com/e\n")
    monkeypatch.setattr(et.ec, "run", lambda cmd, cwd, log: ((cwd / "tables").touch(), (0, ""))[1] if cmd == ["make", "dirac-tables"] else None)
    assert et.main(["kfuzz", g, "-kernel", "fdn", "-repro", "x"]) == 3
    assert capfd.readouterr().out.count("played -kernel fdn -repro x") == 2     # once more after the card data was brought up to date
    assert et.main(["kfuzz", "-o", str(tmp_path / "k"), g]) == 0 and (tmp_path / "k").exists()
    assert len(calls()) == 3 and "example.com/e/dirac/kgen=-N -l" in calls()[0]


def test_kfuzz_that_does_not_build_is_no_result(tmp_path, monkeypatch):
    g, _ = fake_go(tmp_path, monkeypatch, "exit 1")
    (tmp_path / "g/go.mod").write_text("module example.com/e\n")
    assert et.main(["kfuzz", g, "-repro", "x"]) == 2


def test_stopping_the_tool_stops_the_program_it_runs(tmp_path):
    code = f"import sys; sys.path.insert(0, {str(Path(et.__file__).parent)!r}); import engine_try as e; e.shown(['sh', '-c', 'echo $$; exec sleep 60'], '.', None)"
    p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    child = int(p.stdout.readline())
    p.terminate()
    assert p.wait(10) == 143
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)


def test_a_trimmed_build_leaves_no_test_file_unchecked(tmp_path, monkeypatch):
    g, calls = fake_go(tmp_path, monkeypatch, f"""for x in "$@"; do case $x in -overlay=*) cp "${{x#*=}}" {tmp_path}/$1.json;; esac; done
while [ $# -gt 0 ]; do [ "$1" = -o ] && touch "$2"; shift; done; exit $(cat {tmp_path}/code 2>/dev/null || echo 0)""")
    (tmp_path / "g/p/outside_test.go").write_text("package p_test\nfunc TestOutside(t *testing.T) {}\n")
    out = tmp_path / "p.test"
    assert et.trimmed_build(Path(g), "./p", "^TestA$", out) and out.exists()
    hidden = {k: {Path(f).name for f in json.loads((tmp_path / f"{k}.json").read_text())["Replace"]} for k in ("test", "vet")}
    assert hidden == {"test": {"other_test.go"}, "vet": {"outside_test.go"}}       # each file is in at least one of the two
    assert not any("-vet=off" in c for c in calls())
    (tmp_path / "code").write_text("1")
    assert not et.trimmed_build(Path(g), "./p", "^TestA$", out) and not out.exists()
    assert not et.trimmed_build(Path(g), "./p", "^TestNone$", out)


def test_the_short_builds_vet_is_go_tests_own():
    root = subprocess.run(["go", "env", "GOROOT"], capture_output=True, text=True).stdout.strip() if shutil.which("go") else ""
    source = Path(root, "src/cmd/go/internal/test/test.go")
    if not root or not source.exists():
        pytest.skip("no Go source here")
    listed = source.read_text().split("var defaultVetFlags = []string{")[1].split("\n}")[0]
    assert [line.strip(' \t",') for line in listed.splitlines() if line.strip().startswith('"')] == et.TEST_VET


def test_a_short_build_that_fails_alone_is_noted(tmp_path, monkeypatch):
    g, _ = fake_go(tmp_path, monkeypatch, """[ "$1" = vet ] && exit 1; while [ $# -gt 0 ]; do [ "$1" = -o ] && touch "$2"; shift; done""")
    monkeypatch.setattr(et, "NOTES", [])
    assert et.test_binary(Path(g), "./p", "^TestA$").exists() and "short build failed" in et.NOTES[0]
