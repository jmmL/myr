"""Post-write-up cleanup of per-experiment build output (2026-12-15).

Once an experiment is written up (its INDEX status is a verdict, not planned / running / needs-writeup) and has no
pending or running queue job, its *build output* can be rebuilt from git and is only taking disk:

  - `organic/liborganic-<NNN><anything>.dylib`      the Mac engine library pinned for that experiment ("-142a8", "-284-c1study" too)
  - `organic/liborganic-<NNN><anything>[.dylib].h`  its header, once the library itself is gone
  - `organic/runs/<NNN>-*/**/box*.tar.gz`           Kaggle upload bundles
  - `organic/runs/<NNN>-*/**/ubuntu24_libs*/`       Linux libraries for Kaggle: only *.so, *.so.N and *.h files go;
                                                    BUILD_INFO, build logs and util logs stay
  - `organic/runs/kcmd/<NNN>[x]-box/`               the local Kaggle box folder: its box*.tar.gz bundles, box.list and
                                                    Linux library files (other files, e.g. logs, stay)
  - `wt-<NNN>[x]` (or a wt-* on a branch `.../<NNN>[x]-...`): its gorge worktree, by `git worktree remove` (never
                                                    --force), only when clean and its HEAD is on a remote branch

Nothing else is ever a candidate: no results, logs, checkpoints or model weights. A candidate is also kept whenever
something still refers to it (grep of its file name / path; a library also by its name without `.dylib`):
  pending or running QUEUE.json jobs and the scripts they run; an experiments/queue_specs/*.json file only while one of its jobs is pending or
  running (or not yet added to the queue and the file is under SPEC_FRESH_S old; a file with no job ids always pins);
  CROWNED_BOT.md, organic/crown_*.json, AGENTS.md, experiments/COORDINATION.md, experiments/CANDIDATES.tsv, ACTIVE
  rows of LOCKS.tsv; INDEX.tsv rows and reports of *other* experiments only while those are not finished (open
  status, a pending/running job or an ACTIVE lock; a report with no INDEX row counts as open); and code (organic/,
  play/, tools/ .py/.sh) whose file name doesn't carry the experiment's own number (its own run scripts don't pin it).
  The experiment's own report and INDEX row describe the files; they don't keep them, and nor do finished
  experiments' reports or notes that are not experiment reports (reviews, runbooks): they are history.
Libraries named in CROWNED_BOT.md or organic/crown_*.json are never candidates (exp 242: the crowned bot's
liborganic-214.dylib was once removed).
A job, spec or code file whose path names a folder above a candidate (".../133-search-rr/kaggle") keeps everything
under that folder.

This module finds these four kinds. sweep.py (25 Dec 2026) adds the others, decides when to run and is the only code
that deletes; the one exception is Go's build cache, at the end of this file.
"""
from __future__ import annotations

import calendar
import csv
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .store import cascade_skips, load_history, load_queue

FINISHED_STATUSES = {"keep", "discard", "diagnostic", "aborted", "inconclusive", "done", "crash"}   # any other status is open
LIB_FILE_RE = re.compile(r"\.(so|h)$|\.so\.\d+$")
EXP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_(\d{3})_")
CODE_DIRS = ("organic", "play", "tools")
CODE_SUFFIXES = (".py", ".sh")
GIT_TIMEOUT_S = 20
SPEC_FRESH_S = 2 * 86400     # a queue spec whose jobs are not in QUEUE.json yet pins for this long after its last edit
ACTIVE_STATUSES = ("pending", "running", "held", "paused")
RETRY_S = 3 * 86400          # a failed or skipped job may be retried: it keeps what it names while its experiment is open, and this long after
CROWN_FILES = ("CROWNED_BOT.md",)
CROWN_GLOBS = ("organic/crown_*.json", "organic/bots/*.json")
LIB_NAME_RE = re.compile(r"liborganic-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
LIB_SHAPE = r"liborganic-\d{3}(?!\d)[A-Za-z0-9]*(?:-[A-Za-z0-9]+)*(?:\.dylib|(?:\.dylib)?\.h)"
SCRIPT_RE = re.compile(r"(?:organic|tools|play|experiments)/[A-Za-z0-9_./-]+\.(?:sh|py)")


@dataclass
class Candidate:
    exp_id: str
    kind: str            # dylib | box | linux-libs | worktree
    path: Path
    bytes: int
    files: list[Path] = field(default_factory=list)   # linux-libs: the library files to delete

    def rel(self, root: Path) -> str:
        try:
            return str(self.path.relative_to(root))
        except ValueError:
            return str(self.path)


@dataclass
class Kept:
    exp_id: str
    path: str
    reason: str


@dataclass
class ScanResult:
    candidates: list[Candidate] = field(default_factory=list)
    kept: list[Kept] = field(default_factory=list)

    @property
    def total_bytes(self) -> int:
        return sum(c.bytes for c in self.candidates)


def cleanup_config(queue_path: Path) -> dict[str, Any]:
    """The settings. Anything odd reads as the cautious choice: only true (or no word about it) is on."""
    try:
        cfg = (load_queue(queue_path).get("defaults") or {}).get("cleanup", {})
    except Exception:
        cfg = None                          # can't read the settings: do nothing
    if not isinstance(cfg, dict):
        cfg = {"enabled": False}

    def number(key: str, default: float) -> float:
        x = cfg.get(key, default)
        return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0 else default
    kinds = cfg.get("kinds")
    return {"apply": cfg.get("apply") is True, "enabled": cfg.get("enabled", True) is True, "explicit": "enabled" in cfg,
            "records": cfg.get("records") is True,       # also archive the closed jobs and old rows of LOCKS.tsv
            "kinds": [k for k in kinds if isinstance(k, str)] if isinstance(kinds, list) else [],      # what sweep.py may delete; the rest it lists
            "interval_s": number("interval_s", 12 * 3600), "bin_h": number("bin_h", 24), "after_job_gb": number("after_job_gb", 0.5)}


# ---- helpers --------------------------------------------------------------------------------------------------------
def exp_num(exp_id: str) -> str | None:
    m = EXP_RE.match(exp_id)
    return m.group(1) if m else None


def tree_bytes(p: Path) -> int:
    if p.is_symlink():
        return 0
    if p.is_file():
        return p.stat().st_size
    total = 0
    for dirpath, _dirs, files in os.walk(p):
        for f in files:
            fp = os.path.join(dirpath, f)
            if not os.path.islink(fp):
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    pass
    return total


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=GIT_TIMEOUT_S,
                          env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))


def read_index(root: Path) -> dict[str, tuple[str, str]]:
    """exp_id -> (status, raw row text)."""
    out: dict[str, tuple[str, str]] = {}
    try:
        with (root / "experiments" / "INDEX.tsv").open() as fh:
            rows = list(csv.reader(fh, delimiter="\t"))
    except OSError:
        return out
    if not rows or "exp_id" not in rows[0] or "status" not in rows[0]:
        return out
    ie, ist = rows[0].index("exp_id"), rows[0].index("status")
    for r in rows[1:]:
        if len(r) > max(ie, ist):
            out[r[ie]] = (r[ist].strip(), "\t".join(r))
    return out


def _read(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""


@dataclass
class Corpus:
    """Everything that can keep a candidate, split so an experiment's own files can be left out."""
    active: str                         # pending/running jobs + queue specs (also searched for parent folders)
    always: str                         # CROWNED_BOT.md, AGENTS.md, COORDINATION.md, ACTIVE locks rows
    index_rows: dict[str, str]          # exp_id -> INDEX row
    reports: dict[str, str]             # report file name -> text
    code: dict[str, str]                # code path -> text
    active_exps: set[str]               # exp ids with pending/running jobs or an ACTIVE lock
    open_exps: set[str] = field(default_factory=set)     # exp ids not finished: open INDEX status or active
    crown_libs: set[str] = field(default_factory=set)    # library names ("liborganic-214") the crown record names

    def is_open(self, exp_id: str) -> bool:
        return exp_id in self.open_exps or exp_id in self.active_exps or exp_id not in self.index_rows

    def others(self, exp_id: str, num: str) -> Iterable[tuple[str, str]]:
        yield "queue job / queue spec", self.active
        yield "crowned bot / agent rules / candidates / active lock", self.always
        for e, row in self.index_rows.items():
            if e != exp_id and self.is_open(e):
                yield f"INDEX row {e}", row
        for name, text in self.reports.items():
            other = name[:-3] if name.endswith(".md") else name
            if name.startswith(exp_id) or not exp_num(other) or not self.is_open(other):
                continue        # own report, a note that is not an experiment report, or a finished experiment
            yield f"report {name}", text
        own = re.compile(rf"(?<!\d){num}(?!\d)")
        for name, text in self.code.items():
            if not own.search(Path(name).name):
                yield f"code {name}", text


def _spec_job_ids(text: str) -> list[str] | None:
    """Job ids in a queue spec file (one job, a list, or {"jobs": [...]}); None if it can't be read as one."""
    try:
        data = json.loads(text)
    except ValueError:
        return None
    if isinstance(data, dict):
        data = data["jobs"] if isinstance(data.get("jobs"), list) else [data]
    if not isinstance(data, list):
        return None
    return [str(j["id"]) for j in data if isinstance(j, dict) and j.get("id")]


def spec_pins(path: Path, text: str, status: dict[str, str], now: float | None = None) -> bool:
    """A queue spec keeps build output only while one of its jobs is pending or running (exp 242: every old spec
    pinned its experiment's output forever). Jobs not yet added pin while the file is fresh; a file without job
    ids always pins (we can't tell)."""
    ids = _spec_job_ids(text)
    if not ids:
        return True
    if any(status.get(i, "pending") in ACTIVE_STATUSES for i in ids if i in status):
        return True
    if any(i not in status for i in ids):
        try:
            age = (now if now is not None else time.time()) - path.stat().st_mtime
        except OSError:
            return True
        return age < SPEC_FRESH_S
    return False


def lib_names(text: str) -> set[str]:
    """Every library a text names. "liborganic-214-based" may mean liborganic-214, so each shorter name counts too."""
    out: set[str] = set()
    for name in LIB_NAME_RE.findall(text):
        parts = name.split("-")
        out |= {"-".join(parts[:n]) for n in range(2, len(parts) + 1)}
    return out


def lib_of(name: str) -> str:
    """"liborganic-167b" for liborganic-167b.dylib, .h and .dylib.h."""
    return name.split(".", 1)[0]


def crown_libs(root: Path) -> tuple[set[str], str]:
    """Library names the crown record names, and the record's text."""
    texts = [_read(root / f) for f in CROWN_FILES]
    for g in CROWN_GLOBS:
        texts += [_read(p) for p in sorted(root.glob(g))]
    text = "\n".join(texts)
    return lib_names(text), text


def finished(status: str) -> bool:
    return status.strip().lower() in FINISHED_STATUSES


def utc_ts(stamp: Any) -> float | None:
    try:
        return calendar.timegm(time.strptime(str(stamp), "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return None


def _age_s(job: dict[str, Any], now: float) -> float:
    t = utc_ts(job.get("finished_utc"))
    if t is None:                           # never ran (skipped, disabled); a failure without a date counts as fresh
        return 0.0 if job.get("status") == "failed" else float("inf")
    return now - t


def unfinished_jobs(jobs: list[dict[str, Any]], index: dict[str, tuple[str, str]], now: float | None = None) -> list[dict[str, Any]]:
    """Jobs that run, wait, or may still be run again."""
    now = time.time() if now is None else now
    out = []
    for j in jobs:
        st = j.get("status", "pending")
        if st == "done":
            continue
        if st in ("failed", "skipped", "disabled"):
            over = finished(index.get(j.get("exp_id", ""), ("", ""))[0])
            if j.get("replaced_by") or (over and _age_s(j, now) > RETRY_S):
                continue
        out.append(j)
    return out


def build_corpus(root: Path, queue_path: Path, index: dict[str, tuple[str, str]]) -> Corpus:
    jobs = [dict(j) for j in load_history(queue_path).get("jobs", [])]
    act = unfinished_jobs(jobs, index)      # before cascade_skips: a job skipped behind a failure may be retried with it
    cascade_skips(jobs)
    active_exps = {j.get("exp_id", "") for j in act}
    status = {str(j.get("id")): j.get("status", "pending") for j in jobs if j.get("id")}
    parts = [json.dumps(act)]
    # the scripts those jobs run (one level): a job running another experiment's run_NNN.sh needs what it names
    seen: set[str] = set()
    for m in SCRIPT_RE.finditer(parts[0]):
        f = m.group(0)
        if f not in seen and (root / f).is_file():
            seen.add(f)
            parts.append(_read(root / f))
    specs = root / "experiments" / "queue_specs"
    if specs.is_dir():
        for p in sorted(specs.glob("*.json")):
            text = _read(p)
            if spec_pins(p, text, status):
                parts.append(text)
    libs, crown_text = crown_libs(root)
    always = [crown_text, _read(root / "AGENTS.md"), _read(root / "experiments" / "COORDINATION.md"),
              _read(root / "experiments" / "CANDIDATES.tsv")]
    locks = root / "experiments" / "LOCKS.tsv"
    for line in _read(locks).splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) > 4 and cols[2] == "ACTIVE":
            always.append(line)
            for e in (cols[3], *cols[4].split(",")):
                if e.strip():
                    active_exps.add(e.strip())
    reports = {p.name: _read(p) for p in sorted((root / "experiments").glob("*.md"))}
    code: dict[str, str] = {}
    for d in CODE_DIRS:
        base = root / d
        if not base.is_dir():
            continue
        for dirpath, dirs, files in os.walk(base):
            dirs[:] = [x for x in dirs if x not in ("runs", "__pycache__", ".venv", ".venv-coreml", "node_modules")
                       and not x.startswith(".")]
            for f in files:
                if f.endswith(CODE_SUFFIXES):
                    fp = Path(dirpath) / f
                    code[str(fp.relative_to(root))] = _read(fp)
    open_exps = {e for e, (s, _row) in index.items() if not finished(s)}
    return Corpus(active="\n".join(parts), always="\n".join(always),
                  index_rows={e: row for e, (_s, row) in index.items()}, reports=reports, code=code,
                  active_exps=active_exps, open_exps=open_exps, crown_libs=libs)


def _patterns(c: Candidate, root: Path) -> list[re.Pattern]:
    if c.kind == "dylib":     # by file name or by library name ("liborganic-214", as CROWNED_BOT.md may write it)
        return [re.compile(rf"(?<![\w-]){re.escape(lib_of(c.path.name))}(?![\w-])")]
    if c.kind == "worktree":
        return [re.compile(rf"(?<![\w-]){re.escape(c.path.name)}(?![\w-])")]
    rel = c.rel(root)
    short = rel[len("organic/"):] if rel.startswith("organic/") else rel
    return [re.compile(re.escape(short))]


def _parent_patterns(c: Candidate, root: Path) -> list[re.Pattern]:
    """Folders above a run-dir candidate, up to and including the run dir, as whole paths (followed by a quote,
    whitespace, a trailing slash then a quote/space, or the end)."""
    if c.kind not in ("box", "linux-libs"):
        return []
    rel = Path(c.rel(root))
    parts = rel.parts
    out = []
    try:
        i = parts.index("runs")
    except ValueError:
        return []
    first = i + 3 if parts[i + 1:i + 2] == ("kcmd",) else i + 2    # runs/kcmd holds every box: never pins
    for k in range(first, len(parts)):
        anc = "/".join(parts[i:k])
        out.append(re.compile(rf"{re.escape(anc)}/?(?=[\"'\s,;)]|$)", re.M))
    return out


def protected_by(c: Candidate, corpus: Corpus, root: Path) -> str | None:
    num = exp_num(c.exp_id) or ""
    pats = _patterns(c, root)
    for where, text in corpus.others(c.exp_id, num):
        for p in pats:
            if p.search(text):
                return where
    parents = _parent_patterns(c, root)
    for p in parents:
        if p.search(corpus.active):
            return "queue job / queue spec (names a folder above it)"
    if parents:
        for where, text in corpus.others(c.exp_id, num):
            if where.startswith("code ") and any(p.search(text) for p in parents):
                return f"{where} (names a folder above it)"
    return None


# ---- discovery ------------------------------------------------------------------------------------------------------
def _worktrees(root: Path) -> list[tuple[Path, str]]:
    out = []
    for d in [*sorted(root.glob("wt-*")), *sorted(root.glob("gorge/*"))]:
        if d.is_dir() and not d.is_symlink() and (d / ".git").exists():
            try:
                br = _git(["rev-parse", "--abbrev-ref", "HEAD"], d).stdout.strip()
            except (subprocess.TimeoutExpired, OSError):
                br = ""
            out.append((d, br))
    return out


def _wt_num(d: Path, branch: str) -> str | None:
    m = re.fullmatch(r"wt-(\d{3})[a-z]?", d.name)
    if m:
        return m.group(1)
    m = re.search(r"(?:^|/)(\d{3})[a-z]?-", branch)
    return m.group(1) if m else None


REBUILT_RE = re.compile(r"(^|/)(__pycache__|\.cards|node_modules|\.pytest_cache)/|\.(pyc|dylib|so|a|h|test)$|(^|/)(\.DS_Store|\.cards)$")   # .cards by itself is a link to the card tables
BUILT_RE = re.compile(r"(^|/)(target|dist|bin|webdist)/")          # built programs and pages, unless a file there looks like something else
KEPT_RE = re.compile(r"\.(pt|orgw|npz|npy|md|events|jsonl|gz|tsv|csv|log|txt|patch|go|py|sh)$")


def worktree_safe(d: Path) -> str | None:
    """None if it is a linked worktree, clean, in the middle of nothing, without ignored files that can't be rebuilt, and HEAD
    is on a remote branch; else why not. (`git worktree remove` deletes ignored files without a word.)"""
    try:
        if not (d / ".git").is_file():
            return "a repository of its own, not a worktree"
        gd = Path(_git(["rev-parse", "--absolute-git-dir"], d).stdout.strip() or "/nonexistent")
        if not gd.is_dir() or gd.parent.name != "worktrees":
            return "not a linked worktree"
        busy = [x for x in ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "locked") if (gd / x).exists()]
        if busy:
            return f"in the middle of something ({busy[0]})"
        ig = _git(["ls-files", "-z", "--others", "--ignored", "--exclude-standard"], d)
        odd = [x for x in ig.stdout.split("\0") if x and (x.endswith("/") or not (REBUILT_RE.search(x) or BUILT_RE.search(x) and not KEPT_RE.search(x)))]
        if ig.returncode != 0 or odd:
            return f"holds ignored files that may not be rebuildable: {', '.join(odd[:3])}" if odd else "git status failed"
        st = _git(["status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"], d)
        if st.returncode != 0:
            return f"git status failed: {st.stderr.strip()[:80]}"
        if st.stdout.strip():
            return "worktree has uncommitted changes"
        rem = _git(["branch", "-r", "--contains", "HEAD"], d)
        if rem.returncode != 0 or not rem.stdout.strip():
            return "branch not pushed to any remote"
    except (subprocess.TimeoutExpired, OSError) as exc:
        return f"git check failed: {exc}"
    return None


def find_candidates(root: Path, exp_id: str, num: str, worktrees: list[tuple[Path, str]]) -> list[Candidate]:
    out: list[Candidate] = []
    organic = root / "organic"
    for p in sorted(organic.glob(f"liborganic-{num}*")):
        if p.suffix == ".h" and os.path.lexists(organic / f"{lib_of(p.name)}.dylib"):
            continue                    # a header stays as long as its library
        if re.fullmatch(LIB_SHAPE, p.name) and p.is_file() and not p.is_symlink():
            out.append(Candidate(exp_id, "dylib", p, p.stat().st_size))
    run_dirs = sorted((organic / "runs").glob(f"{num}-*"))
    run_dirs += [d for d in sorted((organic / "runs" / "kcmd").glob(f"{num}*-box"))
                 if re.fullmatch(rf"{num}[a-z]?-box", d.name)]
    for rd in run_dirs:
        if not rd.is_dir() or rd.is_symlink():
            continue
        kcmd = rd.parent.name == "kcmd"
        for dirpath, dirs, files in os.walk(rd):
            dp = Path(dirpath)
            libdirs = [x for x in dirs if x.startswith("ubuntu24_libs")]
            for x in libdirs:
                ld = dp / x
                if ld.is_symlink():
                    continue
                lf = [Path(a) / f for a, _d, fs in os.walk(ld) for f in fs
                      if LIB_FILE_RE.search(f) and not os.path.islink(os.path.join(a, f))]
                if lf:
                    out.append(Candidate(exp_id, "linux-libs", ld, sum(f.stat().st_size for f in lf), lf))
            dirs[:] = [x for x in dirs if x not in libdirs]
            for f in files:
                if (f.startswith("box") and f.endswith(".tar.gz")) or (kcmd and f == "box.list"):
                    fp = dp / f
                    if not fp.is_symlink():
                        out.append(Candidate(exp_id, "box", fp, fp.stat().st_size))
    for d, br in worktrees:
        if _wt_num(d, br) == num:
            out.append(Candidate(exp_id, "worktree", d, tree_bytes(d)))
    return out


def scan(root: Path, queue_path: Path) -> ScanResult:
    root = Path(root)
    index = read_index(root)
    corpus = build_corpus(root, queue_path, index)
    wts = _worktrees(root)
    res = ScanResult()
    for exp_id, (status, _row) in sorted(index.items()):
        num = exp_num(exp_id)
        if not num or not finished(status):
            continue
        cands = find_candidates(root, exp_id, num, wts)
        crowned = [c for c in cands if c.kind == "dylib" and lib_of(c.path.name) in corpus.crown_libs]
        res.kept += [Kept(exp_id, c.rel(root), "crowned bot's library (CROWNED_BOT.md / organic/crown_*.json)")
                     for c in crowned]
        cands = [c for c in cands if c not in crowned]
        if not cands:
            continue
        if not (root / "experiments" / f"{exp_id}.md").exists():
            res.kept += [Kept(exp_id, c.rel(root), "no report file") for c in cands]
            continue
        if exp_id in corpus.active_exps:
            res.kept += [Kept(exp_id, c.rel(root), "experiment has pending/running jobs or an ACTIVE lock")
                         for c in cands]
            continue
        for c in cands:
            where = protected_by(c, corpus, root)
            why = f"referenced by {where}" if where else None
            if why is None and c.kind == "worktree":
                why = worktree_safe(c.path)
            if why:
                res.kept.append(Kept(exp_id, c.rel(root), why))
            else:
                res.candidates.append(c)
    return res


def human(n: int) -> str:
    for unit, k in (("GB", 2 ** 30), ("MB", 2 ** 20), ("KB", 2 ** 10)):
        if n >= k:
            return f"{n / k:.1f} {unit}"
    return f"{n} B"
