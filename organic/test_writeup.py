"""When an experiment counts as written up, the queue's draft, the names it asks for and the check on the docs."""
import importlib.util
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from expq import reporting, submit, writeup  # noqa: E402

HEAD = "exp_id\tdate\tagent\tlane\tstatus\thypothesis\tpredicted\tobserved\treport_file\n"
EXP = "2026-12-24_900_x"


def tree(tmp_path, status="running", observed="", report=None, name=True):
    exp = tmp_path / "experiments"
    exp.mkdir()
    (exp / "INDEX.tsv").write_text(HEAD + f"{EXP}\t2026-12-24\tClaude\tx\t{status}\tit helps\t0.51\t{observed}\t\n")
    (exp / "NAMES.json").write_text(json.dumps({"900": {"name": "A test", "about": "Does it help."}} if name else {}))
    if report is not None:
        (exp / f"{EXP}.md").write_text(report)
    return writeup.rows(tmp_path)[0]


def test_a_verdict_without_a_report_or_a_result_is_still_owed(tmp_path):
    row = tree(tmp_path, "keep", "won")
    assert "no report" in writeup.owed(row, tmp_path)
    (tmp_path / "experiments" / f"{EXP}.md").write_text(f"# 900\n{writeup.MARK}\n")
    assert "draft" in writeup.owed(row, tmp_path)
    (tmp_path / "experiments" / f"{EXP}.md").write_text("# 900\nWon.\n")
    assert writeup.owed(row, tmp_path) is None
    assert "no recorded result" in writeup.owed(dict(row, observed="-"), tmp_path)
    assert writeup.owed(dict(row, status="running", observed=""), tmp_path) is None
    assert writeup.owed(dict(row, status="needs-writeup"), tmp_path)


def test_a_finished_experiment_gets_a_draft_with_what_the_queue_knows(tmp_path):
    tree(tmp_path, "needs-writeup")
    queue = tmp_path / "experiments/QUEUE.json"
    queue.write_text(json.dumps({"jobs": [{"id": "900-a", "exp_id": EXP, "status": "done", "resource": "mac-cpu", "commit": "a" * 40,
                                           "run": ["bash", "organic/x.sh"], "run_env": {"SEED": "7"}, "started_utc": "2026-12-24T10:00:00Z",
                                           "finished_utc": "2026-12-24T11:00:00Z",
                                           "gate": {"op": ">"}, "gate_result": {"passed": True, "observed": 0.52, "op": ">", "threshold": 0.5}}]}))
    assert reporting.write_evidence_report(EXP, queue, tmp_path)
    assert not (tmp_path / "experiments" / f"{EXP}.md").exists()          # nothing that a thread's merge could trip over
    text = (tmp_path / writeup.DRAFTS / f"{EXP}.md").read_text()
    for part in (writeup.MARK, "A test", "it helps", "Forecast: 0.51", "mac-cpu", "2026-12-24T10:00:00Z", "SEED=7", "900-a: gate passed"):
        assert part in text
    assert writeup.problems(tmp_path) == ["900: results are in, the write-up is due"]


def test_a_missing_name_is_listed_and_a_job_without_one_is_refused(tmp_path):
    tree(tmp_path, name=False)
    assert writeup.problems(tmp_path) == ["900: no name and description in experiments/NAMES.json"]

    class Commit:
        def __init__(self, names):
            self.names = names

        def exists(self):
            return True

        def text(self, path):
            return self.names if path == writeup.NAMES else ""

        def kind(self, path):
            return "blob"

    data = {"thread": "cmsg_a", "title": "t", "commit": "a" * 40, "jobs": [{"id": "900-a", "exp_id": EXP}]}
    refused = lambda names: [x for x in submit.check_file(data, lambda sha: Commit(names))[0] if "plain name" in x]
    assert refused("{}")
    assert refused('{"900": {"name": "A test", "about": "two\\nlines"}}')
    assert not refused('{"900": {"name": "A test", "about": "Does it help."}}')


def test_the_audit_will_not_record_a_verdict_ahead_of_its_report(tmp_path, capsys):
    spec = importlib.util.spec_from_file_location("audit_under_test", HERE.parent / "experiments/audit.py")
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    tree(tmp_path, "needs-writeup")
    audit.EXP = tmp_path / "experiments"
    assert audit.set_fields(EXP, ["status=keep", "observed=won"]) == 2
    assert writeup.rows(tmp_path)[0]["status"] == "needs-writeup"
    (tmp_path / "experiments" / f"{EXP}.md").write_text("# 900\nWon.\n")
    assert audit.set_fields(EXP, ["status=keep", "observed=won"]) == 0


def test_the_docs_check_fails_on_an_old_champion(tmp_path):
    spec = importlib.util.spec_from_file_location("docs_check", HERE.parent / "tools/docs_check.py")
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    assert check.problems() == []                        # the real docs, as committed
    now = json.loads((HERE.parent / "organic/bots/current.json").read_text())["foundations"]
    for f in ["organic/bots/current.json", now["file"], *check.BLOCKS]:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(HERE.parent / f, tmp_path / f)
    assert check.problems(tmp_path) == []
    cur = json.loads((tmp_path / "organic/bots/current.json").read_text())
    cur["foundations"].update(bot="c99", play="c99-po")
    (tmp_path / "organic/bots/current.json").write_text(json.dumps(cur))
    found = "\n".join(check.problems(tmp_path))
    assert "block is missing or differs" in found and f"calls {now['bot']} the current bot" in found
    check.write(tmp_path)
    assert not any("block" in x for x in check.problems(tmp_path))


def test_a_gates_number_stays_out_of_the_draft_and_the_machines_names_count(tmp_path):
    row = tree(tmp_path, "needs-writeup")
    job = {"id": "900-a", "exp_id": EXP, "status": "done", "resource": "mac-cpu", "gate_result": {"passed": False, "observed": 0.4321}}
    assert "0.4321" not in writeup.draft(row, [job], tmp_path)

    class Commit:            # an older commit that holds no names, checked where NAMES.json has it
        repo = tmp_path
        exists = lambda self: True
        text = lambda self, path: ""
        kind = lambda self, path: "blob"

    data = {"thread": "cmsg_a", "title": "t", "commit": "a" * 40, "jobs": [{"id": "900-a", "exp_id": EXP}]}
    assert not [x for x in submit.check_file(data, lambda sha: Commit())[0] if "plain name" in x]
