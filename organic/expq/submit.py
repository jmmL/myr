"""Checks a job file that a thread submitted through GitHub (AUTOPILOT.md). Used by the thread before it pushes and by the
Mac before it queues anything. A file is taken whole or refused whole, with every reason listed.

  {"thread": "cmsg_...", "title": "...",        who owns the results
   "commit": "<full id>",                       the code the jobs run: a commit on the branch that carries this file
   "after": "<job id>",                         optional place in the queue; default the end
   "jobs": [ ... ],                             QUEUE.json jobs, plus the fields under NEW below
   "do": [{"disable": ID, "reason": "..."}, {"release": ID}, {"move": ID, "after"|"before": ID}, {"retry": ID},
          {"hash": PATH}]}                      asks for the sha256 of a file or folder on the Mac, for `needs`
"""
from __future__ import annotations

import posixpath
import re
import shlex
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import at_commit, sweep, writeup
from .interfaces import Capacities
from .planner import job_resource as planner_resource, resolve_allocation

DIR = "experiments/submit"
LOCAL = {"mac-cpu", "mac-gpu", "mac-gpu-side", "mac-npu", "local-light"}
KAGGLE = {"kaggle-cpu", "kaggle-gpu"}
PASSED = {"id", "exp_id", "stage", "description", "resource", "command", "env", "depends_on", "gate", "wall_cap_h", "cpu_cap_h",
          "stall_min", "heartbeat_s", "accept_cap_exit", "log_path", "use_run_logged", "exclusive", "timing_sensitive", "needs_no_vm",
          "cores", "mem_gb", "match_procs", "shrinks", "cores_per_proc", "speedcheck", "acquire_lock", "kaggle", "approved",
          "give_way_min",  # minutes it may hold a place while it can't start (planner.gave_way)
          "target_bot",  # the bot it is about, like "c1": held when that bot goes out of use (budget.py)
          "waits_for"}   # describe-only, shown by the tracker: it approves and schedules nothing
NEW = {"results",         # the one folder under organic/runs the job may write to
       "needs",           # files git doesn't hold: [{"path", "sha256"}], or {"path", "from": JOB} for a library an earlier job builds
       "builds_lib",      # libraries it makes, organic/liborganic-<number>*.dylib; the queue moves them into place
       "engine_source",   # "this commit": the engine the commit holds in gorge-organic/, which other jobs' checkouts leave out. Or
                          # {"branch": "gorge/...", "commit"}: one from an old engine branch. Either way scripts find it as gorge-src
       "upload",          # instead of a command: {"slug", "box", "libs"}: the queue uploads a Kaggle package the job before it packed
       "mem_from",        # where mem_gb comes from (MEM_FROM below); every Mac job but a local-light one needs it
       "uses",            # cloud sign-ins it needs: ["colab" | "kaggle" | "modal"]; always waits for approval
       "internet",        # may download, without any sign-in
       "look",            # it reads a match: {"at", "result", "plan", "if_over_disable"}
       "expect",          # {"lines": GLOB, "min": N}: fewer result lines than this means it did no work
       "gpu_smoke",       # for a GPU run of more than 2 hours: the job or record of its two-update test (organic/smoke_gpu.py), or why none is needed
       "temp",            # files or folders in `results` nobody needs once the job is done ("*" within a name); the queue deletes them
       "resumable"}       # running it again goes on where it stopped, so the queue may restart it after a crash or time limit
MEM_FROM = ('mem_from must say where mem_gb comes from: {"job": ID} for an earlier job of the same kind whose peak the queue measured, '
            '{"measured_gb": N, "how": "..."} for a peak you measured yourself, or {"first_run": true} for a kind of job that never ran')
MARGIN = 1.1              # what is booked over a measured peak
FIRST_RUN_H = 0.5         # a first run books the most a submitted job may have, and is short: it is there to be measured
DO = ("disable", "release", "move", "retry", "hash")
USES = ("colab", "kaggle", "modal")
INTERPRETERS = ("bash", "python3", "draft-zero/.venv/bin/python")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,60}")      # of a job file
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,60}")
EXP = re.compile(r"\d{4}-\d\d-\d\d_(\d{3})_[A-Za-z0-9._-]+")
SCRIPT = re.compile(r"(organic|experiments|tools|exploit|play)/[A-Za-z0-9_./-]+\.(sh|py)")
SHA = re.compile(r"[0-9a-f]{40}")
HASH = re.compile(r"[0-9a-f]{64}")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]*")
ENV_NO = re.compile(r"(PATH|HOME|SHELL|ENV|BASH_ENV|IFS|PY|TMPDIR|ENABLE_GPU|TARBALL|SSH_.*|PYTHON.*|LD_.*|DYLD_.*|GIT_.*|GO(PATH|CACHE|MODCACHE|PROXY|FLAGS)|"
                    r"QUEUE_.*|MTG_SMOKE.*|KAGGLE.*|COLAB.*|MODAL.*|PYTORCH_MPS.*)")
KAGGLE_KEYS = {"mode", "slug_prefix", "shards", "total_pairs", "hours", "seed", "out_dir", "extra_env"}
KAGGLE_ENV = {"RUN_CMD", "RUN_OUT", "RUN_ENV", "RUN_COPY_MIN", "EVAL_PAIR_OFFSET"}
MAX_MEM_GB, MAX_LIGHT_GB, LONG_H = 10.0, 2.0, 8.0
SMOKE_H = 2.0             # a CUDA run longer than this says which two-update test covers it (experiments/PROTOCOL.md)
MAX_JOBS = 60
RANGES = {"stall_min": (1, 1440), "cpu_cap_h": (0.01, 240), "heartbeat_s": (10, 86400), "match_procs": (0, 64), "cores_per_proc": (0.1, 16),
          "give_way_min": (1, 1440)}
HASHABLE = re.compile(r"(organic/(?!runs/?$|runs/queue-v2)[^/]|draft-zero/data/[^/]|gorge-organic/\.cards)")


class Commit:
    """The files of one commit."""

    def __init__(self, repo: Path, sha: str):
        self.repo, self.sha = Path(repo), sha

    def git(self, *args: str) -> tuple[int, str]:
        r = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True, errors="replace")
        return r.returncode, r.stdout

    def exists(self) -> bool:
        return self.git("cat-file", "-e", f"{self.sha}^{{commit}}")[0] == 0

    def on(self, ref: str) -> bool:
        return self.git("merge-base", "--is-ancestor", self.sha, ref)[0] == 0

    def kind(self, path: str) -> str:
        """"blob", "tree" or "" (git doesn't hold it)."""
        rc, out = self.git("cat-file", "-t", f"{self.sha}:{path}")
        return "" if rc else out.strip()

    def text(self, path: str) -> str:
        return self.git("show", f"{self.sha}:{path}")[1]


def inside(path: Any, top: str) -> bool:
    return isinstance(path, str) and posixpath.normpath(path) == path and path.startswith(top.rstrip("/") + "/") and "\n" not in path


def number(x: Any, lo: float, hi: float) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and lo <= x <= hi


def plain(s: Any, limit: int = 500) -> bool:
    return isinstance(s, str) and len(s) <= limit and s.isprintable()


def script_of(cmd: Any, commit: Commit) -> tuple[str | None, str | None]:
    """(script, None) for `INTERPRETER [-u] SCRIPT args...` with a script the commit holds, else (None, why not)."""
    if not isinstance(cmd, list) or len(cmd) < 2 or not all(plain(x) for x in cmd):
        return None, 'the command must be a list: ["bash" or "python3" or "draft-zero/.venv/bin/python", "path/of/our/script", ...]'
    rest = cmd[2:] if cmd[1] == "-u" else cmd[1:]
    if cmd[0] not in INTERPRETERS:
        return None, f"commands start with one of {', '.join(INTERPRETERS)}, not {cmd[0]!r}"
    s = rest[0] if rest else ""
    if not SCRIPT.fullmatch(s) or posixpath.normpath(s) != s:
        return None, f"{s!r} is not one of our scripts (a .sh or .py under organic, experiments, tools, exploit or play)"
    if s.startswith("organic/expq/") or s == "organic/exp_queue.py" or s == "tools/publish_public.py":
        return None, f"a submitted job may not run {s}"
    if commit.kind(s) != "blob":
        return None, f"{s} is not in commit {commit.sha[:10]}"
    return s, None


def _env(env: Any, cores: Any) -> list[str]:
    if not isinstance(env, dict):
        return ["env must be an object"]
    out = []
    for k, v in env.items():
        if not ENV_NAME.fullmatch(k) or ENV_NO.fullmatch(k):
            out.append(f"env {k} can't be set by a submitted job")
        elif not plain(str(v)):
            out.append(f"env {k} is too long or has odd characters")
    try:
        if "CORES" in env and cores and float(env["CORES"]) > float(cores):
            out.append(f"env CORES {env['CORES']} is more than the {cores} cores it books")
    except (TypeError, ValueError):
        out.append("env CORES must be a number")
    return out


def mem_needed(peak: float) -> float:
    """What to book for a measured peak. Between the cap and the cap less its margin, the cap will do."""
    return max(peak, min(MAX_MEM_GB, peak * MARGIN))


def _mem_from(j: dict) -> list[str]:
    """25 Dec: 5 GB booked for a job that used 12, and three more like it. A guess is refused, with what is missing."""
    m, booked = j.get("mem_from"), j.get("mem_gb")
    if m is None:
        return [f"mem_gb {booked} has nothing behind it. {MEM_FROM}"]
    if not isinstance(m, dict) or set(m) not in ({"job"}, {"measured_gb", "how"}, {"first_run"}):
        return [MEM_FROM]
    if "job" in m:
        return [] if isinstance(m["job"], str) and ID.fullmatch(m["job"]) and m["job"] != j["id"] else ["mem_from.job must be the id of an earlier job"]
    if "first_run" in m:
        if m["first_run"] is True and booked == MAX_MEM_GB and number(j.get("wall_cap_h"), 0, FIRST_RUN_H):
            return []
        return [f"a first run books mem_gb {MAX_MEM_GB:g} and at most {FIRST_RUN_H:g} hours; the longer jobs then name it in their mem_from"]
    if not number(m["measured_gb"], 0.01, 1000) or not plain(m["how"], 200) or len(m["how"].strip()) < 10:
        return ["mem_from needs measured_gb, the peak of all its processes together, and how it was measured, in a few words"]
    need = mem_needed(m["measured_gb"])
    if need > MAX_MEM_GB:
        return [f"it was measured at {m['measured_gb']:g} GB, over the {MAX_MEM_GB:g} GB a submitted job may have: make it smaller, or have it added on the Mac"]
    return [] if booked >= need - 1e-6 else [f"mem_gb {booked:g} is too little for a measured peak of {m['measured_gb']:g} GB: book {need:.1f}"]


def cores_of(j: dict, caps: Capacities) -> float:
    size = resolve_allocation(j, caps)
    return caps.mac_cores if isinstance(size, str) or size.exclusive else size.cores


def own_script(j: dict) -> str:
    return next((x for x in j.get("run") or j.get("command") or [] if isinstance(x, str) and SCRIPT.fullmatch(x)), "")


def other_kind(j: dict, src: dict) -> str | None:
    if planner_resource(src) == planner_resource(j) and own_script(src) == own_script(j):
        return None
    return (f"mem_from: {src['id']} is another kind of job ({own_script(src) or 'no script of ours'} on {planner_resource(src)}); "
            f"name one that ran {own_script(j)} on {planner_resource(j)}")


def mem_short(j: dict, src: dict | None, caps: Capacities) -> str | None:
    """What is wrong with booking j's memory after job src, or None. More cores than src had count as that much more memory."""
    name = j["mem_from"]["job"]
    if src is None:
        return f"mem_from: no job {name}"
    if other_kind(j, src):
        return other_kind(j, src)
    if src.get("status") != "done":
        return f"mem_from: {name} is {src.get('status', 'pending')}: only a job that ran to its end shows the peak"
    try:
        peak = max(float(src.get("used_gb") or 0), float(src.get("observed_peak_gb") or 0))
    except (TypeError, ValueError):
        peak = 0.0
    if not peak:
        return f"mem_from: the queue holds no memory figure for {name} (before this check came in, it noted only processes of 1 GB and more); name another job, or measure it"
    had, asks = cores_of(src, caps), cores_of(j, caps)
    more = max(1.0, asks / had) if had else 1.0
    need = mem_needed(peak * more)
    if float(j["mem_gb"]) >= need - 1e-6:
        return None
    return (f"mem_gb {float(j['mem_gb']):g} is too little: {name} used {peak:g} GB" + (f" on {had:g} cores and this one asks for {asks:g}" if more > 1 else "")
            + (f": book {need:.1f}" if need <= MAX_MEM_GB else f", so it needs {need:.1f} GB and a submitted job may have {MAX_MEM_GB:g}: make it smaller, or have it added on the Mac"))


def _local(j: dict, commit: Commit, caps: Capacities) -> list[str]:
    out, light = [], j["resource"] == "local-light"
    if "kaggle" in j:
        out.append("a Mac job can't have a kaggle part; use resource kaggle-cpu or kaggle-gpu")
    if "upload" in j:
        u = j["upload"]
        if not isinstance(u, dict) or set(u) - {"slug", "box", "libs"} or not re.fullmatch(r"mtg-rl-box-[a-z0-9-]+", str(u.get("slug"))):
            out.append('upload must be {"slug": "mtg-rl-box-...", "box": file, "libs": folder}')
        else:
            out += [f"upload's {k} must be in the job's results folder" for k in ("box", "libs") if not inside(u.get(k), j["results"])]
        odd = {"command", "env", "needs", "uses", "builds_lib", "engine_source", "look", "expect", "internet", "resumable"} & set(j)
        if not light or odd:
            out.append(f"an upload job is local-light and can't have {', '.join(sorted(odd)) or 'another resource'}")
    else:
        script, why = script_of(j.get("command"), commit)
        if why:
            out.append(why)
        elif re.search(r"(^|[/_ ])(read|gather|score)\b", " ".join(j["command"][j["command"].index(script) + 1:])) and "look" not in j:
            out.append("it reads match results, so it needs a `look` that says at which planned look")
    if not number(j.get("mem_gb"), 0.05, MAX_LIGHT_GB if light else MAX_MEM_GB):
        out.append(f"mem_gb must be its honest peak, at most {MAX_LIGHT_GB if light else MAX_MEM_GB:g} GB")
    elif not light:
        out += _mem_from(j)
    if not number(j.get("wall_cap_h"), 0.01, 24):
        out.append("wall_cap_h must be set, at most 24")
    whole = j.get("exclusive") is True or j.get("timing_sensitive") is True
    if j["resource"] in ("mac-cpu", "mac-gpu") and not whole and not number(j.get("cores"), 0.5, caps.mac_cores):
        out.append(f"cores must be set, at most {caps.mac_cores:g} (or exclusive: true for the whole Mac)")
    if light and j.get("cores") is not None and not number(j["cores"], 0, 1):
        out.append("local-light is for work that needs almost no processor time; book mac-cpu")
    if not out:
        size = resolve_allocation(j, caps)
        if isinstance(size, str):
            out.append(size)
    return out


def _kaggle(j: dict) -> list[str]:
    k, out = j.get("kaggle"), []
    if not isinstance(k, dict) or set(k) - KAGGLE_KEYS:
        return [f"kaggle must be an object with only {', '.join(sorted(KAGGLE_KEYS))}"]
    if "command" in j:
        out.append("a Kaggle job has no command of its own: put it in kaggle.extra_env.RUN_CMD")
    odd = {"mem_from", "upload", "uses", "needs", "builds_lib", "engine_source", "look", "expect", "internet", "resumable"} & set(j)
    if odd:
        out.append(f"{', '.join(sorted(odd))} mean nothing on a Kaggle job")
    if k.get("mode") != "command":
        out.append('kaggle.mode must be "command"')
    if not re.fullmatch(r"mtg-rl-[a-z0-9-]{3,40}", str(k.get("slug_prefix"))):
        out.append("kaggle.slug_prefix must look like mtg-rl-314-a")
    if not isinstance(k.get("shards", 1), int) or not number(k.get("shards", 1), 1, 40):
        out.append("kaggle.shards must be 1 to 40")
    if not number(k.get("hours"), 0.05, 12):
        out.append("kaggle.hours must be set, at most 12")
    if not all(isinstance(k.get(x, 0), int) and number(k.get(x, 0), 0, 1e9) for x in ("total_pairs", "seed")):
        out.append("kaggle.total_pairs and kaggle.seed must be whole numbers")
    if not number(j.get("wall_cap_h"), 0.05, 72):
        out.append("wall_cap_h must be set, at most 72")
    if not (k.get("out_dir") == j["results"] or inside(k.get("out_dir"), j["results"])):
        out.append("kaggle.out_dir must be in the job's results folder")
    x = k.get("extra_env") or {}
    if not isinstance(x, dict) or set(x) - KAGGLE_ENV or not all(plain(str(v)) for v in x.values()):
        return out + [f"kaggle.extra_env may only hold {', '.join(sorted(KAGGLE_ENV))}"]
    if not re.fullmatch(r"(bash|python3?) (-u )?organic/[A-Za-z0-9_./-]+\.(sh|py)( [A-Za-z0-9_./=:,+-]+)*", str(x.get("RUN_CMD"))) or ".." in x["RUN_CMD"]:
        out.append("RUN_CMD must be one of our scripts with plain arguments")
    if not re.fullmatch(r"([A-Z][A-Z0-9_]*=[A-Za-z0-9_./:,+-]*( |$))*", str(x.get("RUN_ENV", ""))):
        out.append("RUN_ENV must be NAME=value pairs")
    if set(j.get("env") or {}) - {"DS_SLUG"} or not re.fullmatch(r"mtg-rl-box-[a-z0-9-]+", str((j.get("env") or {}).get("DS_SLUG"))):
        out.append('a Kaggle job\'s env is {"DS_SLUG": "mtg-rl-box-..."} and nothing else')
    return out


def _utc(s: Any) -> bool:
    try:
        return 2000 <= datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%SZ").year < 2100
    except ValueError:
        return False


def _waits_for(w: Any) -> bool:
    if not isinstance(w, dict) or not w or set(w) - {"not_before", "after_job", "text"}:
        return False
    after = w.get("after_job", [])
    return (("not_before" not in w or _utc(w["not_before"]))
            and isinstance(after, list) and ("after_job" not in w or bool(after)) and all(isinstance(x, str) and ID.fullmatch(x) for x in after)
            and ("text" not in w or (plain(w["text"], 200) and bool(w["text"]))))


def check_job(j: Any, commit: Commit, caps: Capacities) -> tuple[list[str], list[str]]:
    """(reasons to refuse, reasons it must wait for approval). Needs nothing but the commit, so a thread can run it."""
    if not isinstance(j, dict) or not ID.fullmatch(str(j.get("id"))):
        return ["every job needs an id of letters, digits, dots and dashes"], []
    out = [f"field {k} can't be set by a submitted job" for k in sorted(set(j) - PASSED - NEW)]
    m = EXP.fullmatch(str(j.get("exp_id")))
    if not m:
        return out + ["exp_id must be the registered experiment, like 2026-12-24_314_name"], []
    res = j.get("resource")
    if not isinstance(res, str) or res not in LOCAL | KAGGLE:
        return out + [f"resource {res!r} can't be submitted (Mac or Kaggle only; Modal and Colab run from a Mac job that `uses` them)"], []
    if not inside(j.get("results"), "organic/runs") or j["results"].count("/") != 2 or j["results"].startswith(("organic/runs/queue", "organic/runs/.")):
        return out + ["results must name the job's own folder, organic/runs/<name>"], []
    if not plain(j.get("description"), 2000) or not j["description"]:
        out.append("description is missing")
    if "stage" in j and not (plain(j["stage"], 80) and j["stage"]):
        out.append("stage must be a short name")
    for f, (lo, hi) in RANGES.items():
        if f in j and not number(j[f], lo, hi):
            out.append(f"{f} must be a number from {lo:g} to {hi:g}")
    if "target_bot" in j and not re.fullmatch(r"[A-Za-z0-9-]{1,20}", str(j["target_bot"])):
        out.append('target_bot must be the name of a bot, like "c1"')
    deps = j.get("depends_on", [])
    if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
        out.append("depends_on must be a list of job ids")
    if "log_path" in j and not (inside(j["log_path"], j["results"]) and j["log_path"].endswith(".log")):
        out.append("log_path must be a .log file in the job's results folder")
    if "waits_for" in j and not _waits_for(j["waits_for"]):
        out.append('waits_for must be {"not_before": "2026-12-26T00:00:00Z", "after_job": [ids], "text": "..."}, any of the three')
    elif "waits_for" in j and j.get("approved", True):
        out.append('waits_for only describes and holds nothing: a job that has to wait also needs "approved": false')
    out += _env(j.get("env", {}), j.get("cores"))
    out += _local(j, commit, caps) if res in LOCAL else _kaggle(j)
    needs = j.get("needs", [])
    if not isinstance(needs, list) or not all(isinstance(n, dict) and set(n) in ({"path", "sha256"}, {"path", "from"}) for n in needs):
        out.append('needs must be a list of {"path", "sha256"} or {"path", "from": job id}')
        needs = []
    for n in needs:
        p = n["path"]
        if not isinstance(p, str) or posixpath.normpath(p) != p or p.startswith(("/", "..", ".git", "queue-src", "experiments/")) or "\n" in p:
            out.append(f"needs: {p!r} is not a path in the project folder")
        elif commit.kind(p):
            out.append(f"needs: {p} is in git already")
        elif p == j["results"] or inside(p, j["results"]):
            out.append(f"needs: {p} is in the job's own results folder; leave it out")
        elif "from" in n and (n["from"] not in deps or not re.fullmatch(r"organic/liborganic-[\w.-]+\.dylib", p)):
            out.append(f"needs: {p} can only come `from` a job in depends_on that builds that library")
        elif "sha256" in n and not HASH.fullmatch(str(n["sha256"])):
            out.append(f"needs: {p} has no sha256")
    libs = j.get("builds_lib", [])
    libs = [libs] if isinstance(libs, str) else libs
    if not isinstance(libs, list) or not all(isinstance(x, str) and re.fullmatch(rf"organic/liborganic-{m[1]}[A-Za-z0-9_-]*\.dylib", x) for x in libs):
        out.append(f"builds_lib must be organic/liborganic-{m[1]}....dylib")
    e = j.get("engine_source")
    if e == at_commit.HERE:
        if commit.kind(f"{at_commit.ENGINE}/go.mod") != "blob":
            out.append(f"engine_source: the commit holds no engine in {at_commit.ENGINE}/")
    elif e is not None and not (isinstance(e, dict) and set(e) == {"branch", "commit"} and re.fullmatch(r"gorge/[A-Za-z0-9_./-]+", str(e["branch"]))
                              and ".." not in e["branch"] and SHA.fullmatch(str(e["commit"]))):
        out.append('engine_source must be "this commit", or {"branch": "gorge/...", "commit": full id} for an engine from before it moved into top/main')
    look = j.get("look")
    if look is not None:
        if not isinstance(look, dict) or set(look) - {"at", "result", "plan", "if_over_disable"} or not isinstance(look.get("at"), int) or look["at"] < 1:
            out.append('look must be {"at": pairs, "result": file, "plan": file, "if_over_disable": [ids]}')
        else:
            if not inside(look.get("result"), j["results"]):
                out.append("look.result must be a file in the job's results folder")
            if not (inside(look.get("plan"), j["results"]) or commit.kind(str(look.get("plan"))) == "blob"):
                out.append("look.plan must be the file that holds the rule: in git, or written to the results folder before the match")
            if not isinstance(look.get("if_over_disable", []), list) or not all(isinstance(x, str) for x in look.get("if_over_disable", [])):
                out.append("look.if_over_disable must be a list of job ids")
            if res not in LOCAL or "gate" in j or j.get("resumable"):
                out.append("a look is a Mac job without a gate, and is never restarted")
            if inside(look.get("plan"), j["results"]) and not deps:
                out.append("look.plan is in the results folder, so the look must wait for the match's blocks: the rule is fixed when the first one starts")
    x = j.get("expect")
    if x is not None and not (isinstance(x, dict) and set(x) == {"lines", "min"} and inside(x["lines"], j["results"]) and number(x["min"], 1, 1e9)):
        out.append('expect must be {"lines": pattern in the results folder, "min": N}')
    t = j.get("temp")
    if t is not None and not (isinstance(t, list) and 0 < len(t) <= 20 and all(inside(p, j["results"]) and "**" not in p and "/." not in p for p in t)):
        out.append("temp must be a list of up to 20 paths in the job's results folder")
    elif t and any(sweep.RESULT.search(x) or (sweep.NETWORK.search(x) and "ckpt" not in p) for p in t for x in p[len(j["results"]) + 1:].split("/")):
        out.append("temp can't name a file that looks like a result, a report, a final network or game records")
    g = j.get("gate")
    if g is not None and not (isinstance(g, dict) and ("path" not in g or inside(g["path"], j["results"]))):
        out.append("the gate must read the job's results folder")
    for flag in ("internet", "resumable", "approved", "exclusive", "timing_sensitive", "use_run_logged", "acquire_lock", "needs_no_vm", "accept_cap_exit", "shrinks", "speedcheck"):
        if not isinstance(j.get(flag, False), bool):
            out.append(f"{flag} must be true or false")
    uses = j.get("uses", [])
    wait = []
    if not isinstance(uses, list) or set(map(str, uses)) - set(USES):
        out.append(f"uses may name {', '.join(USES)}")
    elif uses:
        wait.append(f"uses {' and '.join(uses)}")
        if res not in LOCAL:
            out.append("only a Mac job can use a sign-in")
    if res == "kaggle-gpu":
        wait.append("uses Kaggle GPU hours")
    if "gpu_smoke" in j and not (plain(j["gpu_smoke"], 300) and j["gpu_smoke"]):
        out.append("gpu_smoke must name the run's two-update test, or say why it needs none")
    elif wait and "gpu_smoke" not in j:
        hours = (j.get("kaggle") or {}).get("hours") if res == "kaggle-gpu" else j.get("wall_cap_h") if set(map(str, uses)) & {"colab", "modal"} else 0
        if number(hours, SMOKE_H + 1e-9, 1e4):
            wait[-1] += f", for more than {SMOKE_H:g} hours, and names no two-update test (gpu_smoke; organic/smoke_gpu.py)"
    if (uses or res == "kaggle-gpu") and commit.kind(f"experiments/bids/{m[1]}.json") != "blob":
        wait[-1] += f", and has no bid (experiments/bids/{m[1]}.json)"
    if res in LOCAL and number(j.get("wall_cap_h"), LONG_H + 1e-9, 24):
        wait.append(f"may run for more than {LONG_H:g} hours")
    return [f"{j['id']}: {x}" for x in out], wait


def check_file(data: Any, commit_of: Callable[[str], Commit], caps: Capacities = Capacities()) -> tuple[list[str], dict[str, list[str]]]:
    """Everything that can be checked without the queue: (reasons to refuse, {job id: why it waits for approval})."""
    if not isinstance(data, dict) or set(data) - {"thread", "title", "commit", "after", "jobs", "do"}:
        return ['a job file is {"thread", "title", "commit", "after", "jobs", "do"}'], {}
    bad, wait = [], {}
    if not re.fullmatch(r"cmsg_[A-Za-z0-9]+", str(data.get("thread"))) or not plain(data.get("title"), 80) or not data["title"]:
        bad.append("thread (cmsg_...) and title must say who owns the results")
    jobs, todo = data.get("jobs", []), data.get("do", [])
    if not isinstance(jobs, list) or not isinstance(todo, list) or not (jobs or todo) or len(jobs) > MAX_JOBS:
        return bad + [f"jobs and do must be lists, not both empty, at most {MAX_JOBS} jobs"], {}
    if jobs:
        if not SHA.fullmatch(str(data.get("commit"))):
            return bad + ["commit must be the full id of the commit the jobs run"], {}
        commit = commit_of(data["commit"])
        if not commit.exists():
            return bad + [f"commit {data['commit'][:10]} isn't on this branch, or was never pushed"], {}
        for j in jobs:
            b, w = check_job(j, commit, caps)
            bad += b
            if w:
                wait[j["id"]] = w
        ids = [j.get("id") for j in jobs if isinstance(j, dict)]
        # the commit's names, or those the checking machine already holds: a follow-up from an older commit is not refused
        here = getattr(commit, "repo", None)
        known = (writeup.names_in(here) if here else {}) | writeup.names(commit.text(writeup.NAMES), commit.text(writeup.EXPLAIN))
        nums = {m[1] for j in jobs if isinstance(j, dict) and (m := EXP.fullmatch(str(j.get("exp_id"))))}
        bad += [f'experiment {n} has no plain name and one-line description: add "{n}": {{"name": ..., "about": ...}} to {writeup.NAMES} in that commit'
                for n in sorted(nums - set(known))]
        bad += [f"{i}: the id appears twice" for i in sorted({str(i) for i in ids if ids.count(i) > 1})]
    for a in todo:
        kinds = [k for k in DO if isinstance(a, dict) and k in a]
        extra = {"disable": {"reason"}, "move": {"after", "before"}}
        if len(kinds) != 1 or set(a) - {kinds[0]} - extra.get(kinds[0], set()) or not all(plain(v, 200) for v in a.values()):
            bad.append(f"do: can't read {str(a)[:80]}")
        elif kinds[0] == "move" and len(a) != 2:
            bad.append("do: move needs either after or before")
        elif kinds[0] == "hash" and not (HASHABLE.match(a["hash"]) and posixpath.normpath(a["hash"]) == a["hash"]):
            bad.append(f"do: can only hash data under organic, draft-zero/data or gorge-organic/.cards, not {a['hash']}")
        elif kinds[0] == "disable" and not a.get("reason"):
            bad.append("do: disable needs a reason")
    return bad, wait


def mentions(cmd: list[str], commit: Commit) -> str:
    """The cloud services a job's script names outside its comments: worth a warning when the job doesn't declare them."""
    script, _ = script_of(cmd, commit)
    text = "\n".join(ln for ln in commit.text(script).splitlines() if not ln.lstrip().startswith("#")) if script else ""
    return " and ".join(u for u in ("colab", "modal") if re.search(rf"(?<![A-Za-z]){u}(?![A-Za-z])", text))


def show(cmd: list[str]) -> str:
    return " ".join(shlex.quote(x) for x in cmd)
