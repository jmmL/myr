"""Planned looks at a match. A job with a `look` reads the match at one pair count fixed beforehand, with the match's own
reading script and frozen rule. The queue starts it when the pairs are in, then calls `judge` here to record the verdict:

  "look": {"at": 2000,                     pairs (per set, where a match has two)
           "result": "organic/runs/X/result_2000.json",     what the script writes
           "plan": "organic/matches/X.json",                the file that holds the rule
           "if_over_disable": ["X-mac5"]}                   blocks played ahead, called off if the match ends here

The script exits 0 to play on (or at the last look) and 1 when the match is over, which skips the jobs behind it. Without a
`look` the queue can't tell that 1 from a crash. Scores appear nowhere else: status and alerts never quote a match's log.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from .store import atomic_write, load_queue, mutate_queue, utc_now

DIR = "organic/runs/queue-v2"
FROZEN, VERDICTS = f"{DIR}/frozen.json", f"{DIR}/verdicts.json"


def _load(path: Path, empty: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return empty


def _digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _rule(root: Path, job: dict) -> str | None:
    """Hash of the look's rule file: from the job's own commit if git holds it, else from the folder."""
    plan = job["look"]["plan"]
    if not job["look"].get("plan_in_git"):
        return _digest(Path(root) / plan)
    r = subprocess.run(["git", "show", f"{job['commit']}:{plan}"], cwd=root, capture_output=True)
    return hashlib.sha256(r.stdout).hexdigest() if r.returncode == 0 else None


def _key(job: dict) -> str:
    return f"{job.get('exp_id', '')} {job['look']['plan']}"


def freeze(root: Path, jobs: list[dict]) -> None:
    """Remember each match's rule as it is when the first block starts (a job a look waits for), wherever the rule is kept. Every
    look of the match is held to it. Called every tick."""
    root = Path(root)
    frozen = _load(root / FROZEN, {})
    new, status = {}, {j["id"]: j.get("status", "pending") for j in jobs}
    for j in jobs:
        look, deps = j.get("look"), j.get("depends_on") or []
        if isinstance(look, dict) and look.get("plan") and j.get("status", "pending") in ("pending", "running") and _key(j) not in frozen | new \
                and (not deps or any(status.get(d, "done") in ("running", "done") for d in deps)):
            d = _rule(root, j)
            if d:
                new[_key(j)] = {"sha256": d, "utc": utc_now()}
    if new:
        atomic_write(root / FROZEN, json.dumps(frozen | new, indent=1))


def rule_changed(root: Path, job: dict) -> str | None:
    """Why this look may not use its rule, or None. A match that hasn't started has no rule fixed yet."""
    was = _load(Path(root) / FROZEN, {}).get(_key(job), {}).get("sha256")
    return f"the rule in {job['look']['plan']} changed after it was fixed" if was and was != _rule(root, job) else None


def same_look(a: dict, b: dict) -> bool:
    def key(j):
        return j.get("exp_id", ""), j["look"].get("plan"), j["look"].get("at")
    return isinstance(a.get("look"), dict) and isinstance(b.get("look"), dict) and key(a) == key(b)


def seen_before(root: Path, job: dict) -> bool:
    """Was this look (experiment, rule and pair count) read already, whatever file it wrote?"""
    return any((v["exp_id"], v.get("plan"), v["at"]) == (job.get("exp_id", ""), job["look"]["plan"], job["look"]["at"]) for v in verdicts(root))


def verdicts(root: Path) -> list[dict]:
    return _load(Path(root) / VERDICTS, [])


def _numbers(look: dict) -> dict:
    """The figures worth telling, from either kind of result: one match, or one on both sets."""
    def one(q):
        out = {k: q[k] for k in ("score", "ci95") if isinstance(q.get(k), (int, float))}
        t = (q.get("time") or {}).get("ratio") if isinstance(q.get("time"), dict) else None
        return out | ({"time_ratio": t} if t else {})
    parts = {k: one(look[k]) for k in ("fdn", "mh3", "average") if isinstance(look.get(k), dict)}
    return parts or one(look)


def read(root: Path, job: dict, rc: int, started: float) -> dict:
    """The verdict of a finished look, or ValueError saying why there is none."""
    root, look = Path(root), job["look"]
    path = root / look["result"]
    if rc not in (0, 1):
        raise ValueError(f"the reading script ended with {rc}")
    if not path.exists() or path.stat().st_mtime < started - 2:
        raise ValueError(f"the reading script wrote no {look['result']}")
    if _key(job) not in _load(root / FROZEN, {}):
        raise ValueError(f"the rule in {look['plan']} was never fixed")
    why = rule_changed(root, job)
    if why:
        raise ValueError(why)
    try:
        res = json.loads(path.read_text())
        verdict, looks = str(res["verdict"]), res.get("looks") or [res]
        last = looks[-1]
        seen = int(last.get("planned") or last.get("pairs") or 0)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        raise ValueError(f"can't read {look['result']}: {exc!r}") from exc
    if seen <= 0:
        raise ValueError(f"{look['result']} doesn't say how many pairs it read")
    if verdict == "play on" and seen < look["at"]:         # fewer is right only when an earlier look ended the match
        raise ValueError(f"it read {seen} pairs and plays on, but this look was planned at {look['at']}")
    if seen > look["at"]:
        raise ValueError(f"it read {seen} pairs, but this look was planned at {look['at']}")
    if rc == 1 and verdict == "play on":
        raise ValueError("the reading script failed after writing \"play on\"")
    if seen_before(root, job):
        raise ValueError(f"the look at {look['at']} was already read once")
    return {"job": job["id"], "exp_id": job.get("exp_id", ""), "thread": job.get("thread", ""), "title": job.get("thread_title", ""),
            "at": look["at"], "pairs": seen, "verdict": verdict[:300], "over": verdict != "play on", "numbers": _numbers(last),
            "plan": look["plan"], "result": look["result"], "utc": utc_now()}


def judge(root: Path, job: dict, rc: int, patch: dict, started: float) -> tuple[dict, dict | None]:
    """(runtime patch, verdict or None). Jobs behind the look go on only if the script said so (exit 0), as before."""
    try:
        v = read(root, job, rc, started)
    except ValueError as exc:
        return patch | {"status": "failed", "gate_result": None, "fail_reason": f"no verdict: {exc}"}, None
    n = v["numbers"]
    seen = n.get("score", (n.get("average") or {}).get("score"))
    return patch | {"status": "done", "fail_reason": None, "gate_result": {
        "passed": rc == 0, "observed": seen, "op": "at", "threshold": f"{v['at']} pairs: {v['verdict']}",
        "details": {"pairs": v["pairs"], "score": seen}}}, v


def settle(root: Path, queue: Path, job: dict, v: dict) -> dict:
    """After the verdict is in the queue file: call off blocks played ahead, note what happens next, keep the record."""
    off = set(job["look"].get("if_over_disable") or []) if v["over"] else set()

    def change(data):
        from .store import cascade_skips
        for j in data["jobs"]:
            if j["id"] in off and j.get("status", "pending") == "pending":
                j["status"], j["skip_reason"] = "disabled", f"the match ended at {job['id']}: {v['verdict'][:80]}"
        if off:
            cascade_skips(data["jobs"])
    mutate_queue(queue, change)
    jobs = load_queue(queue)["jobs"]
    v = v | {"next": [j["id"] for j in jobs if job["id"] in j.get("depends_on", []) and j.get("status", "pending") == "pending"],
             "called_off": [j["id"] for j in jobs if job["id"] in str(j.get("skip_reason", "")) and j.get("status") in ("skipped", "disabled")],
             "still_running": [j["id"] for j in jobs if j["id"] in off and j.get("status") == "running"]}
    path = Path(root) / VERDICTS
    atomic_write(path, json.dumps(verdicts(root) + [v], indent=1))
    return v


def words(v: dict) -> str:
    def one(q):
        return f"{q['score']:.4f}" + (f" +- {q['ci95']:.4f}" if "ci95" in q else "") + (f", {q['time_ratio']}x the time" if "time_ratio" in q else "") if "score" in q else ""
    n = v["numbers"]
    s = one(n) if "score" in n else "; ".join(f"{k} {one(q)}" for k, q in n.items() if one(q))
    t = f"look at {v['at']} pairs: {v['verdict']}" + (f" ({s})" if s else "")
    for k, what in (("next", "next"), ("called_off", "called off"), ("still_running", "still running, results not needed")):
        if v.get(k):
            t += f"; {what}: {', '.join(v[k][:6])}" + (f" and {len(v[k]) - 6} more" if len(v[k]) > 6 else "")
    return t
