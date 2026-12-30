"""The parts of engine_check.py that decide whether a failure is new. Stubs stand in for the engine."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pytest  # noqa: E402
import engine_check as ec  # noqa: E402

GO_FAIL = """--- FAIL: TestA (0.01s)
    --- FAIL: TestA/one (0.00s)
    --- PASS: TestA/two (0.00s)
--- FAIL: TestB (0.01s)
FAIL
"""


def test_failed_tests_names_what_each_said():
    out = GO_FAIL.replace("TestB (0.01s)\n", "TestB (0.01s)\n    x_test.go:3: life 2 in /tmp/a/b (0.5s)\n")
    names, unnamed = ec.failed_tests(out)
    assert set(names) == {"TestA/one", "TestB"} and not unnamed
    assert names["TestB"] == ec.failed_tests(out.replace("/tmp/a/", "/tmp/c/"))[0]["TestB"]
    assert names["TestB"] != ec.failed_tests(out.replace("life 2", "life 3"))[0]["TestB"]


def test_verbose_output_keeps_what_each_test_said():
    out = "=== RUN   TestA\n    a_test.go:3: life 2\n--- FAIL: TestA (0.01s)\n=== RUN   TestB\n    b_test.go:1: no fdn deck pool\n--- SKIP: TestB (0.00s)\nFAIL\n"
    assert ec.failed_tests(out)[0] == {"TestA": "a_test.go:3: life 2"}
    assert ec.failed_tests(out.replace("life 2", "life 3"))[0] != ec.failed_tests(out)[0]
    assert ec.test_blocks(out)["TestB"] == ("SKIP", "b_test.go:1: no fdn deck pool")


def test_a_crash_is_never_fully_named():
    for tail in ("panic: boom\n", "signal: killed\n", "FAIL\tx [build failed]\n"):
        assert ec.failed_tests(GO_FAIL + tail)[1]
    assert ec.failed_tests("something odd\nFAIL\n") == ({}, True)


def test_verdict_counts_beyond_the_summary():
    assert ec.verdict_extras(0, "absolute: OK\n") is None
    assert ec.verdict_extras(1, "absolute: FAIL: 1 divergent\n") is None
    assert ec.verdict_extras(1, "absolute: FAIL: 1 divergent, 57 unknown\n") == "57 unknown"
    assert ec.verdict_extras(1, "") and ec.verdict_extras(2, "absolute: OK\n")


def test_kfuzz_summary():
    s = ec.kfuzz_summary("std-mh3: 812 games (0 refused-card, 3 refused-pair, 1 error), 808 clean, 2 divergent, "
                         "1 unmodelled [x=1], 4 capacity [pending=4], 0 hang (lead gorge, surface full)\n")
    assert s == {"games": 812, "refused_card": 0, "refused_pair": 3, "error": 1, "divergent": 2, "unmodelled": 1, "hang": 0}
    assert ec.kfuzz_summary("kfuzz: no such pool\n") is None


def test_replay_signature():
    div = "divergence at decision 5: projection Life\n  Life: ref=1 kernel=2\n  Zone: ref=1 kernel=1\n  x\n"
    assert ec.replay_signature(1, div) != ec.replay_signature(1, div.replace("  x", "  y"))
    stall = 'repro: no divergence in 4 decisions\nrepro: stall "kernel x" (unmodelled=true)\n'
    assert ec.replay_signature(0, stall) != ec.replay_signature(0, stall.replace("in 4", "in 9"))
    assert ec.replay_signature(0, stall.replace("true", "false")) is None
    # a replay that broke is not a failure that can be "the same as before"
    assert ec.replay_signature(2, "kfuzz: no such pool\n") is None
    assert ec.replay_signature(124, "engine_check: timed out\n") is None


def test_only_the_same_failure_on_the_base_counts_as_old(tmp_path, monkeypatch):
    outputs = {"head": "--- FAIL: TestOld (0s)\n    x.go:1: a\n--- FAIL: TestNew (0s)\n    x.go:2: b\n", "base": "--- FAIL: TestOld (0s)\n    x.go:1: a\n"}
    monkeypatch.setattr(ec, "run_go_tests", lambda tree, *a, **k: (1, outputs[tree]))

    class Base:
        def get(self):
            return "base"

    rep = ec.Report()
    ec.check_tests("head", Base(), rep, tmp_path, "label", "./pkg")
    assert [line.split()[1] for line in rep.old] == ["TestOld"]
    assert [line.split()[1] for line in rep.new] == ["TestNew"]


def test_report_fails_only_on_new(capsys):
    rep = ec.Report()
    rep.old.append("known")
    assert ec.report(rep, 7, 0.0, None) == 0
    rep.new.append("fresh")
    assert ec.report(rep, 7, 0.0, None) == 1
    assert "--seed 7" in capsys.readouterr().out


def test_capacity_stalls_are_set_beside_the_base(tmp_path, monkeypatch):
    def log(stalls):
        return (f"p: 300 games (0 refused-card, 0 refused-pair, 0 error), {300 - stalls} clean, 0 divergent, "
                f"0 unmodelled [], {stalls} capacity [], 0 hang (x)\nabsolute: OK\n")

    monkeypatch.setattr(ec, "write_real_decks", lambda *a: None)
    monkeypatch.setattr(ec, "fuzz_runs", lambda work, seed: [("std-otj full", ["-synth", "std-otj"], ["-pairs", "300"])])

    class Base:
        tree = tmp_path

        def get(self):
            return tmp_path

    for head, base, new in ((11, 11, 0), (30, 11, 1)):
        monkeypatch.setattr(ec, "run", lambda cmd, *a, **k: (0, log(base if "kfuzz.base" in cmd[0] else head)))
        rep = ec.Report()
        ec.check_fuzz(tmp_path, Base(), rep, tmp_path, 1, 1, False, [])
        assert len(rep.new) == new and len(rep.old) == 1 - new


def test_card_claims_reach_the_verdict(tmp_path, monkeypatch):
    import card_behaviour as cards

    class Base:
        def get(self):
            return "base"

    monkeypatch.setattr(cards, "compare", lambda gorge, base, out, claims: (["worse"], [f"open on {base}"], ["fixed"], 1))
    monkeypatch.setattr(cards, "dropped", lambda claims: ["x/y is gone"])
    rep = ec.Report()
    ec.check_cards("head", Base(), rep, tmp_path)
    assert (rep.new, rep.old, rep.notes) == (["card claims: worse"], ["card claims: open on base"], ["card claims: fixed", "card claims: x/y is gone"])

    def broken(*a):
        raise cards.RunnerError("two results for one case")

    monkeypatch.setattr(cards, "compare", broken)
    rep = ec.Report()
    ec.check_cards("head", Base(), rep, tmp_path)
    assert rep.new == ["card claims: two results for one case"]


def test_hygiene_audit_splits_errors_and_warnings(monkeypatch):
    import card_spec

    monkeypatch.setattr(card_spec, "audit_repo", lambda *a, **k: [])
    rep = ec.Report()
    ec.check_audit(Path("/nowhere"), "abc123", rep)
    assert rep.new == [] and rep.notes == []

    monkeypatch.setattr(card_spec, "audit_repo", lambda *a, **k: [
        {"severity": "error", "rule": "spell-description-match", "file": "dirac/kgen/a.go", "line": 10, "message": "bad"},
        {"severity": "warn", "rule": "undocumented-approx", "file": "dirac/b.go", "line": 5, "message": "warn"},
    ])
    rep = ec.Report()
    ec.check_audit(Path("/nowhere"), "abc123", rep)
    assert len(rep.new) == 1 and "spell-description-match" in rep.new[0]
    assert len(rep.notes) == 1 and "undocumented-approx" in rep.notes[0]


def test_engine_packages_are_the_changed_ones_that_still_exist(tmp_path):
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path, check=True, capture_output=True)

    def write(name, text="package a\n"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)

    git("init", "-q")
    for name in ("engine/rules/a.go", "engine/cards/a.go", "engine/gone/a.go", "engine/view/a.go", "dirac/a.go"):
        write(name)
    git("add", "-A")
    git("commit", "-qm", "base")
    write("engine/rules/testdata/x/y.json", "{}")    # test data, new and untracked
    write("engine/cards/a.go", "package a // changed\n")
    write("engine/new/a.go")
    write("dirac/a.go", "package a // changed\n")
    write("engine/view/README.md", "text")
    git("rm", "-q", "engine/gone/a.go")
    assert ec.engine_packages(tmp_path, "HEAD") == ["./engine/cards", "./engine/new", "./engine/rules"]


def test_an_engine_inside_the_one_repository(tmp_path):
    """Names are given from the engine's folder, the rest of the repository doesn't count, and a base from before the move is refused."""
    def git(*a):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()

    def write(name, text="package a\n"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    top = tmp_path / "gorge-organic"
    git("init", "-q", "-b", "top/main")
    write("organic/a.py")
    git("add", "-A")
    git("commit", "-qm", "before")
    before = git("rev-parse", "HEAD")
    write("gorge-organic/go.mod", "module x\n")
    write("gorge-organic/engine/rules/a.go")
    write("gorge-organic/dirac/support/refused/a.json", '"card": "Fear",')
    git("add", "-A")
    git("commit", "-qm", "joined")
    joined = git("rev-parse", "HEAD")
    write("organic/a.py", "changed")
    write("gorge-organic/engine/rules/a.go", "package a // changed\n")
    write("gorge-organic/dirac/new.go")
    assert ec.prefix(top) == "gorge-organic/" and ec.prefix(tmp_path) == ""
    assert ec.uncommitted(top) == [" M engine/rules/a.go", "?? dirac/new.go"]
    assert ec.git(top, "diff", "--name-only", joined) == "engine/rules/a.go"
    assert ec.engine_packages(top, joined) == ["./engine/rules"]
    assert ec.refused_names(top, joined) == ec.refused_names(top) == {"Fear"}
    git("checkout", "-qb", "work")
    assert ec.base_commit(top, None) == joined
    with pytest.raises(ec.CheckError, match="before the engine moved"):
        ec.base_commit(top, before)


def test_a_printed_line_does_not_cut_a_message_short():
    out = "=== RUN   TestA\n    a_test.go:3: first\nprinted\n    a_test.go:4: second (0.31s)\n--- FAIL: TestA (0.40s)\n=== RUN   TestB\n--- SKIP: TestB (0.00s)\n"
    assert ec.test_blocks(out) == {"TestA": ("FAIL", "a_test.go:3: first\na_test.go:4: second "), "TestB": ("SKIP", "")}


def test_the_real_decks_of_a_run_hold_every_draftable_card():
    import random
    rows = [{"deck": str(i), "cards": f"17 Island|1 Common{i % 9}"} for i in range(5000)] + [
        {"deck": f"r{i}", "cards": f"17 Island|1 Rare{i}|1 Common{i}"} for i in range(4)]
    want = {"Island", *(f"Common{i}" for i in range(9)), *(f"Rare{i}" for i in range(4))}
    for seed in range(30):
        pick = ec.deal(rows, 40, want, random.Random(seed))
        assert len({r["deck"] for r in pick}) == 40
        assert {e.split(" ", 1)[1] for r in pick for e in r["cards"].split("|")} >= want
        assert pick == ec.deal(rows, 40, want, random.Random(seed))


def test_an_old_deck_list_is_an_error():
    import random
    import pytest
    with pytest.raises(ec.CheckError, match="Newcard"):
        ec.deal([{"deck": "a", "cards": "17 Island"}] * 4, 2, {"Newcard"}, random.Random(1))


def test_the_lists_in_use_hold_every_draftable_card():
    import csv
    import gzip
    for s, path in ec.REAL_LISTS.items():
        with gzip.open(path, "rt") as f:
            held = {e.split(" ", 1)[1] for r in csv.DictReader(f, delimiter="\t") for e in r["cards"].split("|")}
        with open(ec.DRAFTABLE / f"{s.upper()}.tsv", newline="") as f:
            assert {r["card"] for r in csv.DictReader(f, delimiter="\t")} <= held
