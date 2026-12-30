"""Which experiments still owe a write-up or a plain name, and the draft the queue fills in from its own records.

An experiment is written up when its INDEX status is a verdict, its report exists, the report is no longer the queue's
draft, and `observed` says what happened. Until then it owes one, whatever its status says. Names and one-line
descriptions live in experiments/NAMES.json (tools/queueviz/explain.json may hold a fuller one).

    python3 organic/expq/writeup.py              what is owed, and any doc that disagrees on the bots in use
    python3 organic/expq/writeup.py 327          start experiment 327's report from the queue's draft
"""
from __future__ import annotations

import csv
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLOSED = {"keep", "discard", "inconclusive", "diagnostic", "aborted", "crash", "done"}
MARK = "<!-- UNWRITTEN: the queue's draft. Write the verdict, then delete this line. -->"
DRAFTS = "experiments/drafts"
NAMES, EXPLAIN = "experiments/NAMES.json", "tools/queueviz/explain.json"
DUE = "results are in, the write-up is due"
NAMED_FROM = 178          # older experiments are history; every one from here on has a name


def rows(root: Path) -> list[dict]:
    with (Path(root) / "experiments/INDEX.tsv").open(newline="") as fh:
        return list(csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE))


def number(exp_id: str) -> str:
    parts = exp_id.split("_")
    return parts[1] if len(parts) > 1 else ""


def report(row: dict, root: Path) -> Path | None:
    root = Path(root)
    named = row.get("report_file") or ""
    tries = [root / "experiments" / f"{row['exp_id']}.md"] + ([root / named, root / "experiments" / named] if named else [])
    return next((p for p in tries if len(p.name) < 250 and p.is_file()), None)


def owed(row: dict, root: Path) -> str | None:
    """Why this experiment still owes its write-up, or None."""
    status = row.get("status", "")
    if status == "needs-writeup":
        return DUE
    if status not in CLOSED:
        return None
    path = report(row, root)
    if path is None:
        return f"marked {status} with no report"
    if MARK in path.read_text(errors="replace"):
        return f"marked {status}, but the report is still the queue's draft"
    if (row.get("observed") or "").strip() in ("", "-"):
        return f"marked {status} with no recorded result"
    return None


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def good_name(entry) -> bool:
    """A name and a one-line description, both in plain words."""
    return isinstance(entry, dict) and all(
        isinstance(entry.get(k), str) and entry[k].strip() and "\n" not in entry[k] and len(entry[k]) <= limit
        for k, limit in (("name", 60), ("about", 200)))


def names(names_text: str, explain_text: str = "") -> dict[str, dict]:
    """{experiment number: {"name", "about"}} from the two files' text."""
    def load(text):
        try:
            data = json.loads(text)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}
    out = {k: v for k, v in load(names_text).items() if good_name(v)}
    explained = load(explain_text).get("experiments")
    for num, e in (explained if isinstance(explained, dict) else {}).items():
        if not isinstance(e, dict):
            continue
        entry = {"name": e.get("name"), "about": out.get(num, {}).get("about") or e.get("what")}
        if isinstance(entry["name"], str) and isinstance(entry["about"], str):
            out[num] = entry
    return out


def names_in(root: Path) -> dict[str, dict]:
    def text(rel):
        p = Path(root) / rel
        return p.read_text() if p.is_file() else ""
    return names(text(NAMES), text(EXPLAIN))


def _docs(root: Path) -> list[str]:
    path = Path(root) / "tools/docs_check.py"
    if not path.is_file():
        return []
    spec = importlib.util.spec_from_file_location("docs_check", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.problems(Path(root))


def problems(root: Path) -> list[str]:
    """Everything owed, one line each."""
    root = Path(root)
    all_rows, known = rows(root), names_in(root)
    out = [f"{number(r['exp_id'])}: {why}" for r in all_rows if (why := owed(r, root))]
    for r in all_rows:
        num = number(r["exp_id"])
        if num[:3].isdigit() and int(num[:3]) >= NAMED_FROM and num not in known:
            out.append(f"{num}: no name and description in {NAMES}")
    return out + _docs(root)


def _when(jobs: list[dict]) -> str:
    start = sorted(j["started_utc"] for j in jobs if j.get("started_utc"))
    end = sorted(j["finished_utc"] for j in jobs if j.get("finished_utc"))
    return f"{start[0] if start else 'unknown'} to {end[-1] if end else 'unknown'}"


def _rule(job: dict, root: Path) -> str:
    plan = job["look"].get("plan") or ""
    if job["look"].get("plan_in_git") and job.get("commit"):
        r = subprocess.run(["git", "show", f"{job['commit']}:{plan}"], cwd=root, capture_output=True, text=True, errors="replace")
        text = r.stdout if r.returncode == 0 else ""
    else:
        p = Path(root) / plan
        text = p.read_text(errors="replace") if p.is_file() else ""
    text = " ".join(text.split())
    return f"`{plan}`: " + (f"`{text[:600]}`" if text else "not readable here")


def draft(row: dict, jobs: list[dict], root: Path) -> str:
    """A report with everything the queue knows. The verdict is left to a person or a thread."""
    num = number(row["exp_id"])
    named = names_in(root).get(num) or next(({"name": j["exp_name"], "about": j.get("exp_about", "")} for j in jobs if j.get("exp_name")), {})
    lines = ["---", f"id: {row['exp_id']}", f"date: {row.get('date', '')}", "status: needs-writeup", "---", "",
             f"# {num}: {named.get('name') or row['exp_id']}", "", MARK, "", named.get("about", ""), "",
             "## Question and forecast", "", row.get("hypothesis") or "(none registered)", "",
             f"Forecast: {row.get('predicted') or '(none registered)'}", "", "## Rule set beforehand", ""]
    rules = [f"- {j['id']}: look at {j['look'].get('at')} pairs, {_rule(j, root)}" for j in jobs if j.get("look")]
    rules += [f"- {j['id']}: gate `{json.dumps(j['gate'], sort_keys=True)[:300]}`" for j in jobs if j.get("gate")]
    lines += rules or ["The queue holds no rule for these jobs. Quote the report or plan that set one, or say none was set."]
    machines = sorted({str(j.get("resource")) for j in jobs})
    lines += ["", "## Setup", "", f"- Ran: {_when(jobs)}", f"- Machines: {', '.join(machines)}",
              f"- Code: {', '.join(sorted({str(j['commit'])[:10] for j in jobs if j.get('commit')})) or 'not recorded by the queue'}", ""]
    for j in jobs:
        run = j.get("run") or ((j.get("kaggle") or {}).get("extra_env") or {}).get("RUN_CMD") or j.get("command")
        env = j.get("run_env") or j.get("env") or {}
        lines.append(f"- {j['id']} ({j.get('status')}): `{' '.join(map(str, run)) if isinstance(run, list) else run}`"
                     + (f" with `{' '.join(f'{k}={v}' for k, v in sorted(env.items()))}`" if env else ""))
    lines += ["", "## Result", ""]
    path = Path(root) / "organic/runs/queue-v2/verdicts.json"
    seen = [v for v in (_json(path) or []) if isinstance(v, dict) and v.get("exp_id") == row["exp_id"]]
    found = [f"- {v.get('job')}: at {v.get('at')} pairs the rule says **{v.get('verdict')}**; numbers `{json.dumps(v.get('numbers'), sort_keys=True)}`" for v in seen]
    # only whether a gate passed: this text is published, and a gate's number can be an unfinished match's score
    found += [f"- {j['id']}: gate {'passed' if j['gate_result'].get('passed') else 'failed'} (the number is in the job's result files)"
              for j in jobs if j.get("gate_result") and not j.get("look")]
    lines += found or ["The queue recorded no score. Take it from the jobs' result files, or say that there is none."]
    lines += ["", "## Verdict", "", "(to write)", ""]
    return "\n".join(lines).replace(str(Path.home()), "~")


def scrubbed(text: str) -> str:
    """No names or addresses into a file that gets committed: the queue's own rule for what leaves the Mac."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from expq.autopilot import scrub
    return scrub(text)


def main(argv: list[str]) -> int:
    if not argv:
        out = problems(ROOT)
        print("\n".join(out) or "nothing owed")
        return 1 if out else 0
    key = argv[0]
    hit = [r for r in rows(ROOT) if r["exp_id"] == key or number(r["exp_id"]) == key.zfill(3)]
    if len(hit) != 1:
        print(f"{len(hit)} experiments match {key}")
        return 1
    exp = hit[0]["exp_id"]
    local = ROOT / DRAFTS / f"{exp}.md"
    text = local.read_text() if local.is_file() else ""
    if not text:       # a cloud thread: the Mac publishes its drafts beside the queue's board
        for remote in ("private", "origin"):
            subprocess.run(["git", "fetch", "-q", remote, "queue-control"], cwd=ROOT, capture_output=True)
            r = subprocess.run(["git", "show", f"{remote}/queue-control:drafts.json"], cwd=ROOT, capture_output=True, text=True)
            if r.returncode == 0:
                text = json.loads(r.stdout).get(exp, "")
                break
    if not text:
        print(f"the queue has no draft for {exp}; start from experiments/TEMPLATE.md")
        return 1
    if report(hit[0], ROOT):          # never overwritten: a plan written at registration takes what it needs from the draft
        print(f"{report(hit[0], ROOT).relative_to(ROOT)} exists already; add what it lacks from the queue's draft:\n\n{scrubbed(text)}")
        return 0
    (ROOT / "experiments" / f"{exp}.md").write_text(scrubbed(text))
    print(f"experiments/{exp}.md written from the queue's draft")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
