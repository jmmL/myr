"""tools/exp.py on a made-up repository: numbers are taken once, and closing changes every file it should."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp

REPO = Path(__file__).resolve().parent.parent
HEAD = (REPO / "experiments/INDEX.tsv").read_text().split("\n", 1)[0]
ROW = "\t".join(["2026-12-20_{0}_{1}", "2026-12-20", "Claude", "x", "{2}", "h"] + ["-"] * 6 + ["experiments/2026-12-20_{0}_{1}.md", "-", "-"]) + "\n"
NEW = ["new", "--slug", "quiet-search", "--name", "Search without noise", "--about", "See if it wins.", "--lane", "search-az",
       "--hypothesis", 'It "wins" more', "--predicted", "value=0.51", "--date", "2026-12-27"]


def sh(*a, cwd):
    return subprocess.run([str(x) for x in a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def clone(tmp, name):
    sh("git", "clone", "-q", "-b", "top/main", tmp / "hub", tmp / name, cwd=tmp)
    for k, v in (("user.name", "t"), ("user.email", "t@example.invalid")):
        sh("git", "config", k, v, cwd=tmp / name)
    return tmp / name


@pytest.fixture
def one(tmp_path, monkeypatch):
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(k, raising=False)
    seed = tmp_path / "seed"
    (seed / "experiments/bids").mkdir(parents=True)
    e = seed / "experiments"
    (e / "INDEX.tsv").write_text(HEAD + "\n" + ROW.format(300, "old", "running") + ROW.format(301, "thought", "planned"))
    (e / "NAMES.json").write_text('{\n    "300": {"name": "Old", "about": "Old."},\n    "301": {"name": "Thought", "about": "A thought."}\n}\n')
    (e / "bids/300.json").write_text('{\n "id": "300",\n "status": "open"\n}\n')
    (e / "2026-12-20_300_old.md").write_text("---\nstatus: running\n---\n# Old\n")
    shutil.copy(REPO / "experiments/TEMPLATE.md", e)
    sh("git", "init", "-q", "-b", "top/main", cwd=seed)
    sh("git", "add", "-A", cwd=seed)
    sh("git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "s", cwd=seed)
    sh("git", "clone", "-q", "--bare", seed, tmp_path / "hub", cwd=tmp_path)
    return clone(tmp_path, "one")


def index(root):
    return {r["exp_id"]: r for r in exp.rows_of((root / "experiments/INDEX.tsv").read_text())}


def test_new_takes_the_next_number_and_writes_everything(one, capsys):
    assert exp.main(NEW, one) == 0
    assert "2026-12-27_302_quiet-search is on top/main" in capsys.readouterr().out
    assert sh("git", "status", "--short", cwd=one) == "" and "302" not in (one / "experiments/INDEX.tsv").read_text()     # this folder is left alone
    sh("git", "merge", "-q", "origin/top/main", cwd=one)
    row = index(one)["2026-12-27_302_quiet-search"]
    assert row["status"] == "planned" and row["hypothesis"] == 'It "wins" more' and None not in row and None not in row.values()
    assert json.loads((one / "experiments/NAMES.json").read_text())["302"]["name"] == "Search without noise"
    text = (one / "experiments/2026-12-27_302_quiet-search.md").read_text()
    assert "id: 2026-12-27_302_quiet-search" in text and "# 302: Search without noise" in text and "value=0.51" in text
    assert len(sh("git", "worktree", "list", cwd=one).splitlines()) == 1


def test_two_at_the_same_time_get_two_numbers(one, tmp_path, monkeypatch):
    two, real, raced = clone(tmp_path, "two"), exp.register, []

    def slow(tree, num, a):
        out = real(tree, num, a)
        if not raced:                       # the other one pushes between our look and our push
            raced.append(num)
            assert exp.main([x.replace("quiet", "loud") for x in NEW], two) == 0
        return out
    monkeypatch.setattr(exp, "register", slow)
    assert exp.main(NEW, one) == 0
    sh("git", "pull", "-q", cwd=one)
    assert {i.split("_")[1] for i in index(one)} == {"300", "301", "302", "303"}


def test_a_number_used_only_in_this_folder_is_not_given_out(one, capsys):
    (one / "experiments/2026-12-27_305_mine.md").write_text("not committed\n")
    (one / "experiments/bids/307s.json").write_text("{}")
    assert exp.main(["next"], one) == 0 and capsys.readouterr().out == "308\n"


def test_a_refused_push_takes_no_number(one, tmp_path, capsys):
    hook = tmp_path / "hub/hooks/pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\necho not today >&2\nexit 1\n")
    hook.chmod(0o755)
    assert exp.main(NEW, one) == 1
    assert "not today" in capsys.readouterr().err


CLOSE = ["close", "300", "--verdict", "discard", "--observed", "value=0.49"]


def test_close_sets_the_row_the_report_and_the_bid(one, capsys):
    assert exp.main(CLOSE, one) == 0
    row = index(one)["2026-12-20_300_old"]
    assert (row["status"], row["observed"]) == ("discard", "value=0.49")
    assert "status: discard" in (one / "experiments/2026-12-20_300_old.md").read_text()
    assert json.loads((one / "experiments/bids/300.json").read_text())["status"] == "done"


def test_what_never_ran_is_closed_only_when_the_user_asked(one, capsys):
    (one / "experiments/2026-12-20_301_thought.md").write_text("---\nstatus: planned\n---\n")
    a = ["close", "301", "--verdict", "aborted", "--observed", "not run"]
    assert exp.main(a, one) == 1 and index(one)["2026-12-20_301_thought"]["status"] == "planned"
    assert exp.main([*a, "--user-asked"], one) == 0


def test_close_names_waiting_jobs_and_calls_them_off_on_the_mac(one, capsys):
    jobs = [{"id": "300-a", "exp_id": "2026-12-20_300_old", "status": "done"}, {"id": "300-b", "exp_id": "2026-12-20_300_old", "status": "pending"},
            {"id": "301-x", "exp_id": "2026-12-20_301_thought", "status": "pending", "depends_on": ["300-b"]}]
    q = one / "experiments/QUEUE.json"
    q.write_text(json.dumps({"version": 1, "jobs": jobs}))
    (one / "experiments/LOCKS.tsv").write_text("track\tstatus\tactive_exp\n")
    assert exp.main(CLOSE, one) == 0
    out = capsys.readouterr().out
    assert "still waiting in the queue: 300-b" in out and "301-x" in out
    assert json.loads(q.read_text())["jobs"][1]["status"] == "pending"
    jobs[2]["depends_on"], more = ["300-b"], {"id": "301-y", "exp_id": "2026-12-20_301_thought", "status": "pending", "depends_on": ["301-x"]}
    q.write_text(json.dumps({"version": 1, "jobs": [*jobs, more]}))
    before = (one / "experiments/INDEX.tsv").read_text()
    assert exp.main([*CLOSE, "--jobs"], one) == 1 and "301-x, 301-y" in capsys.readouterr().err        # another experiment's jobs
    assert (one / "experiments/INDEX.tsv").read_text() == before
    q.write_text(json.dumps({"version": 1, "jobs": jobs[:2]}))
    assert exp.main([*CLOSE, "--jobs"], one) == 0
    off = json.loads((one / "experiments/QUEUE.archive.json").read_text())["jobs"]
    assert {j["id"]: j["status"] for j in off} == {"300-a": "done", "300-b": "disabled"} and not json.loads(q.read_text())["jobs"]


def test_a_running_experiment_is_not_closed(one, capsys):
    (one / "experiments/QUEUE.json").write_text(json.dumps({"version": 1, "jobs": [{"id": "300-a", "exp_id": "2026-12-20_300_old", "status": "running"}]}))
    assert exp.main(CLOSE, one) == 1 and "still running: 300-a" in capsys.readouterr().err
