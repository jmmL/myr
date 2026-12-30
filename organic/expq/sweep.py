"""Clears out files nobody needs any more (25 Dec 2026). Runs by itself, started by the scheduler as a low-priority
process of its own: every 12 hours, and after a job that wrote a lot. How to use it: experiments/COORDINATION.md section 8.

Only inside the project folder: there is no permission to clean outside it (25 Dec 2026).

It works from a list of what may go. A file can only be removed as one of these kinds:
  dylib, box, linux-libs, worktree   build output of finished experiments, found by cleanup.py
  temp       what a job declared in its `temp` field, once the job is done and no unfinished job could want it
  save       in-between saves of a finished run (.../ckpt/u00040.pt) whose final network is there and backed up: its sha256 is in an
             experiments/notes/*archived-networks*.tsv
  unpacked   a folder or file that is, byte for byte, in the archive beside it, which stays (finished experiments only)
  cache      Python and Go caches, known by their contents
Everything else big is only listed, with the reason. A kind is deleted only if QUEUE.json names it in defaults.cleanup.kinds;
the others are listed too.

What stops a removal, whatever the kind (`Guard.refuses`, asked again right before each one, under the queue's lock): a link, or
a link elsewhere that leads to it; a path outside the project; git tracks it, doesn't ignore it, or it is in another repository; experiments/
cleanup_keep.tsv, the champions' files or Battlesphere's scripts name it; a job that runs, waits or may be retried names it, or
names its run folder; a program has it open; it was touched in the last day (declared temporary: since its job ended); it was
declared temporary but holds a network that is no in-between save, or something named like a result, a report or game records.
If any of that can't be found out, nothing is removed.

Everything removed first goes to organic/runs/queue-v2/bin for a day (`exp_queue.py cleanup --restore ID`), at least an hour if the disk is nearly full.
What a new job names by then is put back, at the latest just before that job starts. Every step is a line in organic/runs/queue-v2/cleanup_log.jsonl.

    python3 organic/expq/sweep.py list --root ~/Projects/mtg-rl      only looks; works from any checkout
"""
from __future__ import annotations

import argparse
import calendar
import contextlib
import fcntl
import fnmatch
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "expq"
from expq import cleanup, hostmem, planner, writeup  # noqa: E402
from expq.cleanup import human  # noqa: E402
from expq.store import ACTIVE_STATUSES, atomic_write, file_lock, in_test_mode, is_live_path, load_history, load_queue, utc_now  # noqa: E402

KINDS = ("dylib", "box", "linux-libs", "worktree", "temp", "save", "unpacked", "cache")
OWN = "organic/runs/queue-v2"
KEEP_FILE = "experiments/cleanup_keep.tsv"
SETTLED_S = 86400.0            # nothing touched more recently than this goes (what a job declared temporary may)
CHECK_S = 5.0                  # how often a sweep looks whether it has to make way
HURRY_S = 3600.0               # how long something stays in the bin at least, however full the disk is
RETRY_S = 600.0                # wait between two starts
BIG = 200 * 2 ** 20            # unexplained things this big are listed
MIN_BYTES = {"unpacked": 10 * 2 ** 20, "cache": 5 * 2 ** 20}
BIN_ID = re.compile(r"\d{8}T\d{6}-\d+")
RUNS = r"(?:organic|exploit)/runs/[^/]+"
SAVE = re.compile(rf"{RUNS}/(?:.+/)?ckpt/u\d{{5,6}}\.(?:pt|orgw)")
# What each kind may look like. A path that doesn't match is never removed, whoever proposes it.
SHAPE = {"dylib": re.compile("organic/" + cleanup.LIB_SHAPE),
         "box": re.compile(r"organic/runs/(?:kcmd/)?\d{3}[^/]*/(?:.+/)?(?:box[^/]*\.tar\.gz|box\.list)"),
         "linux-libs": re.compile(r"organic/runs/(?:kcmd/)?\d{3}[^/]*/(?:.+/)?ubuntu24_libs[^/]*/(?:.+/)?[^/]+(?:\.so|\.h|\.so\.\d+)"),
         "worktree": re.compile(r"(?:gorge/)?[^/]+"),
         "temp": re.compile(r"organic/runs/[^/]+/.+"),
         "save": SAVE,
         "unpacked": re.compile(rf"{RUNS}/.+"),
         "cache": re.compile(r".+")}
RESULT = re.compile(r"^(final|net|pick|best|report|verdict|results?|summary|games?|plan|rules?|open_rule|bottom_rule|INDEX|README)([^A-Za-z].*)?$|"
                    r"\.(md|events|jsonl|jsonl\.gz|tsv|csv)$|^(scores?|elo|match(es)?)([^A-Za-z].*)?$", re.I)
NETWORK = re.compile(r"\.(pt|orgw|pth|onnx|safetensors)$", re.I)
ARCHIVE = re.compile(r"(.+?)\.(tar\.gz|tgz|tar|tarbin|zip|gz)$")
CACHE_DIRS = ("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache")
GO_CACHE_README = "This directory holds cached build artifacts from the Go build system."
TOKEN = re.compile(r"(?<![A-Za-z0-9_.@+*?\[\]-])[A-Za-z0-9_.@+*?\[\]-]*(?:/[A-Za-z0-9_.@+*?\[\]-]+)+")
FILLED_IN = re.compile(r"\$\{[^}\n]*\}|\$\([^)\n]*\)|\$\w+|\{[^{}\s]*\}")      # $N, ${N}, {201,202}, a Python {n}
HALF_NAME = re.compile(r"(?:liborganic|(?<![\w-])wt)-(?![\w])")                     # "liborganic-" + n, wt-$N
RANGES = (r"""\bseq\s+(?:-[fst]\s*(?:"[^"\n]*"|'[^'\n]*'|[^\s"']+)\s+|-(?![fst])\S+\s+)*["']?(\d{3})["']?\s+(?:\d{1,2}\s+)?["']?(\d{3})(?!\d)""", r"\{(\d{3})\.\.(\d{3})(?:\.\.\d+)?\}", r"\brange\(\s*(\d{3})\s*,\s*(\d{3})(?!\d)")
NUMBER = r"(?<![\d.])\d{3}(?!\d)"
RECORDS = re.compile(r"experiments/(QUEUE[^/]*|queue_events[^/]*|INDEX\.tsv|LOCKS\.tsv|CANDIDATES\.tsv|NAMES\.json|cleanup_keep\.tsv)|organic/runs/queue-v2/.*")
TOPS = ("organic", "exploit", "experiments", "play", "gorge", "gym", "tools", "queue-src")


class MakeWay(Exception):
    """A timing job or a game started, or the sweep was switched off."""


@dataclass
class Item:
    kind: str
    path: str                    # from the project folder
    bytes: int
    why: str                     # why it may go, or for a doubtful one why it doesn't
    exp_id: str = ""
    files: list[str] = field(default_factory=list)      # linux-libs: only these files
    archive: str = ""            # unpacked: the copy that stays
    stamp: list[int] = field(default_factory=list)      # ... as it was when it was compared
    asked: bool = False          # this very one was named for removal: only a job that names it brings it back
    tree: str = ""               # asked, worktree with uncommitted files: the git tree they must be, which the repository can rebuild
    before: float = 0.0          # temp: when its job ended; nothing in it may be newer

    def parts(self) -> list[str]:
        return self.files or [self.path]


@dataclass
class Result:
    go: list[Item] = field(default_factory=list)
    doubtful: list[Item] = field(default_factory=list)
    jobs: list[dict[str, Any]] = field(default_factory=list)      # what the jobs that set it off had written


# ---- paths ----------------------------------------------------------------------------------------------------------------
def related(a: str, b: str) -> bool:
    """a is b, or in it, or above it; b may hold wildcards. Capitals don't count: they don't on the Mac's disk."""
    return all(fnmatch.fnmatchcase(x, y) for x, y in zip(a.lower().split("/"), b.lower().split("/")))


def sort_paths(text: str) -> tuple[set[str], bool]:
    """(every path a text names, from the project folder; whether it also names one that could mean every run or library: that one is
    left out). "runs/x/y" stands for organic/runs/x/y too, and what a script fills in ("organic/runs/$N-done") for anything."""
    text = FILLED_IN.sub("*", text)
    out, vague = set(), bool(HALF_NAME.search(text))
    for t in set(TOKEN.findall(text)):
        c = [x for x in t.split("/") if x not in ("", ".")]
        starts = [i for i, x in enumerate(c) if x in TOPS or x == "runs" or x.startswith("wt-")]
        for i in starts:
            p = c[i:]
            if p[0] == "runs":
                p = ["organic", *p]
            runs = p[1:2] == ["runs"]
            if len(p) < (3 if runs else 1 if p[0].startswith("wt-") else 2) or p == ["organic", "runs", "kcmd"]:
                vague |= runs                            # "organic/runs/" + name
                continue
            own = p[3 if p[2:3] == ["kcmd"] and len(p) > 3 else 2] if runs else p[1] if len(p) > 1 else p[0]
            if "*" in own and len(re.sub(r"liborganic-|\.dylib|\.h|[^A-Za-z0-9]", "", own)) < 3:
                vague = True
                continue
            out.add("/".join(p))
    return out, vague


def paths_in(text: str) -> set[str]:
    return sort_paths(text)[0]


def strings(x: Any) -> list[str]:
    """Every text in a job, as it is (json.dumps would turn a line end into the letters \\n)."""
    if isinstance(x, dict):
        return [s for k, v in x.items() for s in (str(k), *strings(v))]
    if isinstance(x, (list, tuple)):
        return [s for v in x for s in strings(v)]
    return [x] if isinstance(x, str) else []


def run_folder(path: str) -> str | None:
    """"197-depth-clean" for anything under organic/runs/197-depth-clean."""
    p = path.split("/")
    if p[1:2] != ["runs"] or len(p) < 3:
        return None
    return p[3] if p[2] == "kcmd" and len(p) > 3 else p[2]


def follow(root: Path, text: str, depth: int = 3) -> dict[str, str]:
    """The scripts, plans and lists a text names, and what those name: {path: text}, the text itself under "". The queue's own
    records are left out: they name every experiment there ever was."""
    out, new = {"": text}, [text]
    for _ in range(depth):
        more = []
        for p in sorted({x for t in new for x in paths_in(t)} - set(out)):
            f = root / p
            try:
                if p.endswith((".sh", ".py", ".json", ".txt", ".tsv", ".yaml", ".toml")) and not RECORDS.fullmatch(p) and f.is_file() and f.stat().st_size < 2 ** 20:
                    out[p] = f.read_text(errors="replace")
                    more.append(out[p])
            except OSError:
                continue
        new = more
    return out


def numbers_in(text: str) -> set[str]:
    """Every three-digit number, also those inside "seq 200 205", {200..205} and range(200, 206)."""
    out = set(re.findall(NUMBER, text))
    for pat in RANGES:
        for a, b in re.findall(pat, text):
            out |= {f"{n:03d}" for n in range(int(a), int(b) + 1)}
    return out


class Named:
    """What some jobs name: in their own fields, and in the scripts and plans those lead to."""

    def __init__(self, root: Path, jobs: list[dict], more: Iterable[str] = ()):
        pieces = follow(root, "\n".join([*strings(jobs), *more]))
        text = "\n".join(pieces.values())
        sorted_ = {p: sort_paths(t) for p, t in pieces.items()}
        self.paths = real_paths(root, set().union(*(x[0] for x in sorted_.values())))
        self.words, self.text, self.asked = set(re.findall(r"[\w-]+", text.lower())), text, {}
        # Experiment numbers: those a job's own fields hold, those a script sets or loops over ("N=201", "for n in 201 202"), and every
        # number in a file that puts a path together ("organic/runs/$1-done"), in one that calls such a file, and in a short plan (.json).
        told = "\n".join(strings([{k: v for k, v in j.items() if k not in ("description", "note", "notes", "exp_id", "exp_name", "exp_about")} for j in jobs]))
        sets = "\n".join(re.findall(r"=[ \"']*\d{3}(?!\d)|\bfor\s+\w+(?:\s*,\s*\w+)*\s+in\b[^\n;]*", text))
        self.numbers = set(re.findall(r"(?<!\d)\d{3}(?!\d)", told + "\n" + sets)) | numbers_in(told + "\n" + sets)
        vague = {p for p, (_, v) in sorted_.items() if v}
        for p, t in pieces.items():
            if p and (p in vague or sorted_[p][0] & vague or p.endswith(".json") and len(t) < 2 ** 16):
                self.numbers |= numbers_in(t)

    def word(self, word: str) -> bool:
        """Does the text hold this word by itself, whatever its capitals?"""
        word = word.lower()
        if re.fullmatch(r"[\w-]+", word):
            return word in self.words
        if word not in self.asked:
            self.asked[word] = re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", self.text, re.I) is not None
        return self.asked[word]

    def why(self, kind: str, rel: str) -> str | None:
        for p in self.paths:
            if related(rel, p):
                return f"a job that isn't finished names {p}"
        folder, name = run_folder(rel), rel.rsplit("/", 1)[-1]
        if folder and self.word(folder):
            return f"a job that isn't finished names {folder}"
        if kind in ("dylib", "worktree") and self.word(cleanup.lib_of(name) if kind == "dylib" else name):
            return "a job that isn't finished names it"
        num = re.search(r"(?<!\d)\d{3}(?!\d)", folder or name)
        if num and kind != "temp" and num[0] in self.numbers:
            return f"a job that isn't finished works with number {num[0]}"
        return None


def real_paths(root: Path, paths: set[str]) -> set[str]:
    """The paths, and where they lead if a link is on the way."""
    top, out = os.path.realpath(root) + "/", set(paths)
    for p in paths:
        if "*" not in p:
            to = os.path.realpath(root / p)
            if to.startswith(top) and to[len(top):].count("/") >= 1:
                out.add(to[len(top):])
    return out


# ---- what is on the disk ----------------------------------------------------------------------------------------------------
@dataclass
class Disk:
    """One walk over the project folder. Links are noted, never followed."""
    groups: dict[str, int] = field(default_factory=dict)      # run folder, worktree or top folder -> bytes
    links: dict[str, list[str]] = field(default_factory=dict) # where links lead (real path) -> the links that do
    saves: list[str] = field(default_factory=list)
    archives: list[str] = field(default_factory=list)
    caches: list[str] = field(default_factory=list)


def group_of(rel: str) -> str:
    p = rel.split("/")
    n = 4 if p[:3] == ["organic", "runs", "kcmd"] else 3 if p[1:2] == ["runs"] else 2 if p[0] in ("organic", "gorge", "exploit", "play") else 1
    return "/".join(p[:n])


def disk_bytes(st: os.stat_result) -> int:
    """What deleting the file would free: nothing while another name leads to the same data."""
    return st.st_blocks * 512 if st.st_nlink <= 1 else 0


def walk(root: Path, tick: Callable[[], None]) -> Disk:
    d, todo = Disk(), [""]
    while todo:
        rel = todo.pop()
        tick()
        plain = not re.search(r"(^|/)(\.venv[^/]*|venv|site-packages|node_modules|\.git)(/|$)", rel) and not rel.startswith(("queue-src", OWN))
        try:
            entries = list(os.scandir(root / rel if rel else root))
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as exc:                 # links in there would go unseen
            raise RuntimeError(f"can't read {rel}: {exc.strerror}") from None
        for e in entries:
            r = f"{rel}/{e.name}" if rel else e.name
            try:
                if e.is_symlink():
                    d.links.setdefault(os.path.realpath(e.path), []).append(r)
                elif e.is_dir(follow_symlinks=False):
                    todo.append(r)
                    if plain and (e.name in CACHE_DIRS or go_cache(Path(e.path))):
                        d.caches.append(r)
                else:
                    g = group_of(r)
                    d.groups[g] = d.groups.get(g, 0) + disk_bytes(e.stat(follow_symlinks=False))
                    if plain and SAVE.fullmatch(r):
                        d.saves.append(r)
                    elif plain and ARCHIVE.match(e.name) and re.match(RUNS + "/", r):
                        d.archives.append(r)
            except OSError:
                continue
    return d


def go_cache(p: Path) -> bool:
    try:
        return GO_CACHE_README in (p / "README").read_text(errors="replace")[:400]
    except OSError:
        return False


def tree(root: Path, rel: str, tick: Callable[[], None] = lambda: None) -> tuple[list[str], int, float]:
    """(files, bytes freed, newest change) of a file or folder. Raises ValueError at a link or anything that is no plain file."""
    top = root / rel
    st = top.lstat()
    if top.is_symlink():
        raise ValueError(f"{rel} is a link")
    if top.is_file():
        return [rel], disk_bytes(st), max(st.st_mtime, st.st_ctime)
    files, size, newest = [], 0, max(st.st_mtime, st.st_ctime)
    todo = [rel]
    while todo:
        cur = todo.pop()
        tick()
        for e in os.scandir(root / cur):
            r, st = f"{cur}/{e.name}", e.stat(follow_symlinks=False)
            if e.is_symlink():
                raise ValueError(f"{r} is a link")
            newest = max(newest, st.st_mtime, st.st_ctime)
            if e.name == ".git":                   # a file in a worktree, a folder in a repository
                raise ValueError(f"{cur} is a repository or a worktree")
            if e.is_dir(follow_symlinks=False):
                todo.append(r)
            elif e.is_file(follow_symlinks=False):
                files.append(r)
                size += disk_bytes(st)
            else:
                raise ValueError(f"{r} is no plain file")
    return files, size, newest


def open_files() -> set[str] | None:
    """Every file this user's programs have open or run from, and their working folders. None if it can't be told. The Claude app's virtual
    machine doesn't count: it holds every folder open that was ever shared with it."""
    try:
        r = subprocess.run(["lsof", "-n", "-P", "-w", "-u", str(os.getuid()), "-Fpcn"], capture_output=True, text=True, errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if f"p{os.getpid()}" not in r.stdout.splitlines():        # it doesn't even see this program: not to be trusted
        return None
    out, vm = set(), False
    for ln in r.stdout.splitlines():
        if ln.startswith("p"):
            vm = False
        elif ln.startswith("c"):
            vm = ln[1:].startswith("com.apple.Virtua")
        elif ln.startswith("n/") and not vm:
            out.add(os.path.realpath(ln[1:]))
    return out or None


def git_marks(wt: Path) -> list[Path]:
    """The files git touches when someone adds, commits or switches in a worktree."""
    try:
        m = re.match(r"gitdir: (.+)", (wt / ".git").read_text())
    except OSError:
        return []
    return [p for x in ("index", "logs/HEAD") if m for p in [wt / m[1].strip() / x] if p.exists()]


# ---- when to make way ----------------------------------------------------------------------------------------------------------
def in_the_way(root: Path, queue: Path, ps: Callable[[], str] | None = None) -> str | None:
    """Why no sweep may run now, or None."""
    for j in load_queue(queue)["jobs"]:
        if j.get("status") in ACTIVE_STATUSES and planner.job_resource(j) in ("mac-cpu", "mac-gpu") and planner.is_timing(j):
            return f"{j['id']} has the Mac to itself"
    try:
        text = ps() if ps else subprocess.run(["ps", "-A", "-ww", "-o", "command="], capture_output=True, text=True, errors="replace", timeout=20, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return "can't see what is running"
    for ln in text.splitlines():
        s = hostmem.battlesphere_state(ln.strip(), root, time.time())
        if s in ("live", "unknown"):
            return "a Battlesphere game is on" if s == "live" else "can't tell whether a Battlesphere game is on"
    return None


# ---- what must stay --------------------------------------------------------------------------------------------------------------
class Guard:
    WATCHED = ("CROWNED_BOT.md", "experiments/CANDIDATES.tsv", "experiments/INDEX.tsv", "experiments/LOCKS.tsv", KEEP_FILE, "organic/crown_*.json",
               "organic/bots/*.json", "organic/matches/*.json", "play/*.sh", "experiments/queue_specs/*.json")

    def __init__(self, root: Path, queue: Path, disk: Disk, opened: Callable[[], set[str] | None], now: float):
        self.root, self.queue, self.disk, self.look, self.now = root, queue, disk, opened, now
        self.opened, self.opened_t = opened(), time.monotonic()
        self.load()

    def signature(self) -> tuple:
        """Changes whenever a job or a file that decides what stays does."""
        files = [p for g in self.WATCHED for p in sorted(self.root.glob(g))]
        jobs = [{k: v for k, v in j.items() if k not in ("cpu_s", "observed_peak_gb", "observed_peak_utc", "shards_state")} for j in load_history(self.queue)["jobs"]]
        return (hashlib.sha256(json.dumps(jobs, sort_keys=True).encode()).hexdigest(), tuple((str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in files))

    def load(self) -> None:
        root = self.root
        self.sign = self.signature()

        def read(pattern: str) -> list[str]:            # raises if one is there and can't be read
            return [p.read_text(errors="replace") for p in sorted(root.glob(pattern))]
        self.keep = read_keep(root)
        self.index = cleanup.read_index(root)
        if not self.index:
            raise RuntimeError("can't read experiments/INDEX.tsv")
        crown = read("CROWNED_BOT.md")
        if not crown or not crown[0]:
            raise RuntimeError("can't read CROWNED_BOT.md")
        text = "\n".join([*crown, *(t for g in self.WATCHED[1:2] + self.WATCHED[5:9] for t in read(g))])
        self.champions = real_paths(root, paths_in(text))
        self.champion_libs = {x.lower() for x in cleanup.lib_names(text)}
        self.restored = [p.lower() for e in read_log(root) if e.get("event") == "restored" for p in e.get("paths", [])]
        jobs = load_history(self.queue)["jobs"]
        self.jobs = cleanup.unfinished_jobs(jobs, self.index, self.now)
        status = {str(j.get("id")): j.get("status", "pending") for j in jobs}
        self.locks = [ln for t in read("experiments/LOCKS.tsv") for ln in t.splitlines() if "\tACTIVE\t" in ln]
        specs = [p.read_text(errors="replace") for p in sorted(root.glob("experiments/queue_specs/*.json"))
                 if cleanup.spec_pins(p, p.read_text(errors="replace"), status)]
        self.named = Named(root, [*self.jobs, *({"spec": t} for t in specs)], self.locks)
        self.rows = {r.get("exp_id"): r for r in writeup.rows(root)}

    def refresh(self) -> bool:
        """Read everything again if a job came in or a file that decides changed."""
        if self.signature() == self.sign:
            return False
        self.load()
        return True

    def look_again(self) -> None:
        if time.monotonic() - self.opened_t > 60:
            self.opened, self.opened_t = self.look(), time.monotonic()

    def wants(self, kind: str, rel: str, exp_id: str) -> str | None:
        """Who still needs it, by the records alone (quick: asked under the queue's lock). None if nobody does."""
        for pat, why in self.keep:
            if related(rel, pat):
                return f"kept on purpose: {why}"
        for p in self.champions:
            if related(rel, p):
                return f"the champions' files or Battlesphere use {p}"
        name = rel.rsplit("/", 1)[-1]
        if kind == "dylib" and cleanup.lib_of(name).lower() in self.champion_libs:
            return "a champion's library"
        why = self.named.why(kind, rel)
        if why:
            return why
        if kind == "temp" and self.locked(cleanup.exp_num(exp_id) or "", exp_id):
            return "an active lock names its experiment"
        if any((rel.lower() + "/").startswith(p + "/") or p.startswith(rel.lower() + "/") for p in self.restored):
            return "someone took it out of the bin again"
        if kind in ("dylib", "box", "linux-libs", "worktree", "save", "unpacked"):
            return self.number_waits(cleanup.exp_num(exp_id) or "")
        return None

    def refuses(self, it: Item) -> str | None:
        """Why it has to stay, or None: the records, the file itself, the programs that run, and git."""
        for rel in it.parts():
            why = self.odd(it, rel) or self.wants(it.kind, rel, it.exp_id) or self.used(it, rel)
            if why:
                return why
        return None if it.kind == "worktree" else self.git_says(it.parts())

    def odd(self, it: Item, rel: str) -> str | None:
        """Is it what and where it claims to be?"""
        root, full = self.root, self.root / rel
        if not SHAPE[it.kind].fullmatch(rel) or os.path.normpath(rel) != rel or rel.startswith(("/", "..", ".git", "queue-src", OWN)):
            return "not a path this kind of file has"
        try:
            if os.path.realpath(full) != os.path.join(os.path.realpath(root), rel) or not os.path.lexists(full):
                return "gone, or a link"
            if full.lstat().st_dev != root.stat().st_dev:
                return "on another disk"
            at = root
            for part in rel.split("/"):                  # on the Mac RUNS finds runs, but git tells them apart
                if part not in os.listdir(at):
                    return "spelled differently on the disk"
                at = at / part
        except OSError as exc:
            return str(exc)
        if it.archive and self.stamp(it.archive) != it.stamp:
            return f"{it.archive} changed since they were compared"
        return None

    def stamp(self, rel: str) -> list[int]:
        try:
            st = (self.root / rel).lstat()
            return [st.st_ino, st.st_size, st.st_mtime_ns]
        except OSError:
            return []

    def used(self, it: Item, rel: str) -> str | None:
        """Does something lead to it or have it open, was it touched, does it hold something else?"""
        full = self.root / rel
        real = os.path.realpath(full)
        link = link_to(self.disk, real, rel)
        if link:
            return f"{link} is a link to it"
        if self.opened is None:
            return "can't tell which files are open"
        if any(o == real or o.startswith(real + "/") for o in self.opened):
            return "a program has it open"
        try:
            if it.kind == "worktree":
                newest = max(p.lstat().st_mtime for p in (full, *full.iterdir(), *git_marks(full)))
                if not all(os.path.realpath(p).startswith(os.path.realpath(self.root) + "/") for p in git_marks(full)):
                    return "its repository is outside the project folder"
                return "touched in the last day" if self.now - newest < SETTLED_S else cleanup.worktree_safe(full)
            files, _size, newest = tree(self.root, rel)
        except (OSError, ValueError) as exc:
            return str(exc)
        if it.kind == "temp":
            if newest > it.before + 300:
                return "declared temporary, but it changed after its job ended"
            top = "/".join(rel.split("/")[:3]) + "/"
            for f in files:
                if any(RESULT.search(x) for x in f[len(top):].split("/")) or (NETWORK.search(f) and not SAVE.fullmatch(f)):
                    return f"holds what looks like a result: {f}"
        elif self.now - newest < SETTLED_S:
            return "touched in the last day"
        if it.kind == "cache" and not is_cache(self.root, rel, files):
            return "holds more than a cache does"
        return None

    def git_says(self, rels: list[str]) -> str | None:
        if not (self.root / ".git").exists():
            return "the project folder is no git checkout"
        for up in {p for rel in rels for p in Path(rel).parents} | {Path(r) for r in rels}:
            if up != Path(".") and (self.root / up / ".git").exists():
                return "inside another repository"
        env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_LITERAL_PATHSPECS="1")
        try:
            for i in range(0, len(rels), 200):
                r = subprocess.run(["git", "ls-files", "-z", "--", *rels[i:i + 200]], cwd=self.root, capture_output=True, text=True, timeout=120, env=env)
                if r.returncode or r.stdout:
                    return "git holds it"
            r = subprocess.run(["git", "check-ignore", "-z", "--stdin"], input="".join(x + "\0" for x in rels), cwd=self.root, capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired):
            return "git didn't answer"
        return None if set(r.stdout.split("\0")) - {""} == set(rels) else "untracked, and git doesn't ignore it"

    # ---- experiments
    def number_waits(self, num: str) -> str | None:
        """Why the files of this experiment number must wait, or None. Two experiments may share a number: then both must be finished."""
        exps = [e for e in self.index if num and cleanup.exp_num(e) == num]
        if not exps:
            return "belongs to no registered experiment"
        for e in exps:
            if not cleanup.finished(self.index[e][0]) or not (self.root / "experiments" / f"{e}.md").exists():
                return "its experiment isn't written up"
            if any(j.get("exp_id") == e for j in self.jobs):
                return "its experiment has unfinished jobs"
            owes = writeup.owed(self.rows.get(e, {}), self.root)
            if owes:
                return f"its experiment isn't written up: {owes}"
            if self.locked(num, e):
                return "an active lock names its experiment"
        return None

    def locked(self, num: str, exp_id: str) -> bool:
        return any(exp_id and exp_id in ln or num and re.search(rf"(?<!\d){num}(?!\d)", ln) for ln in self.locks)

    def experiment(self, rel: str) -> tuple[str, str | None]:
        """(experiment, why its files must wait or None) from the number its run folder starts with."""
        m = re.match(r"(\d{3})(?!\d)", run_folder(rel) or "")
        num = m[1] if m else ""
        return next((e for e in self.index if num and cleanup.exp_num(e) == num), ""), self.number_waits(num)


def read_keep(root: Path) -> list[tuple[str, str]]:
    f = root / KEEP_FILE
    if not f.exists():                                   # a list-only run from a newer checkout than the project folder
        f = Path(__file__).resolve().parents[2] / KEEP_FILE
    rows = [ln.split("\t") for ln in f.read_text().splitlines()[1:] if ln.strip() and not ln.startswith("#")]
    if not rows or any(len(r) != 2 for r in rows):
        raise RuntimeError(f"{KEEP_FILE} can't be read")
    return [(r[0].strip("/"), r[1]) for r in rows]


# ---- finding ----------------------------------------------------------------------------------------------------------------------
def sha256(p: Path, tick: Callable[[], None]) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for b in iter(lambda: fh.read(2 ** 20), b""):
            h.update(b)
            tick()
    return h.hexdigest()


def job_folder(job: dict) -> str | None:
    """The run folder a job writes to."""
    p = job.get("results") or (job.get("kaggle") or {}).get("out_dir") or os.path.dirname(str(job.get("log_path", "")))
    p = os.path.normpath(str(p))
    return "/".join(p.split("/")[:3]) if re.match(r"organic/runs/[^/]+", p) and not p.startswith("organic/runs/queue") else None


def find_temp(root: Path, jobs: list[dict], g: Guard) -> tuple[list[Item], list[Item]]:
    go: dict[str, Item] = {}
    stay: dict[str, Item] = {}
    unfinished = {j["id"] for j in g.jobs}
    waits = {j["id"]: set(j.get("depends_on") or []) for j in jobs}
    for j in jobs:
        top = job_folder(j)
        if not isinstance(j.get("temp"), list) or not top:
            continue
        behind, grew = {j["id"]}, True
        while grew:                                      # every job that waits for it, or for one that does
            more = {i for i, d in waits.items() if d & behind} - behind
            behind |= more
            grew = bool(more)
        why, ended = None, cleanup.utc_ts(j.get("finished_utc"))
        if j["id"] in unfinished or not ended:
            why = "declared temporary, but its job may run again"
        elif behind & unfinished or any(x.get("exp_id") == j.get("exp_id") for x in g.jobs):
            why = "declared temporary, but other jobs of its experiment aren't finished"
        for pat in j["temp"]:
            if not isinstance(pat, str) or not pat.startswith(top + "/") or ".." in pat.split("/") or "**" in pat:
                continue
            for p in sorted(root.glob(pat)):
                rel = str(p.relative_to(root))
                try:
                    size = tree(root, rel)[1]
                except (OSError, ValueError):
                    size = 0
                (stay if why else go)[rel] = Item("temp", rel, size, why or f"{j['id']} declared it temporary", j.get("exp_id", ""), before=max(ended or 0.0, go[rel].before if rel in go else 0.0))
    return [i for p, i in go.items() if p not in stay], list(stay.values())      # two jobs may share a path


def backed_up(root: Path) -> set[str]:
    """sha256 of every network an index of archived networks lists. Only indexes git holds count."""
    try:
        held = cleanup._git(["ls-files", "--", "experiments/notes/*archived-networks*.tsv"], root).stdout.splitlines()
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {x for p in held for x in re.findall(r"\b[0-9a-f]{64}\b", cleanup._read(root / p))}


NO_NOTES = (":!experiments/notes/*cleanup*", ":!experiments/notes/*archived-networks*", ":!experiments/cleanup_keep.tsv")


def grep(root: Path, *args: str) -> list[str] | None:
    """Lines of `git grep` over the tracked files, or None if it can't be told."""
    try:
        r = subprocess.run(["git", "grep", *args], cwd=root, capture_output=True, text=True, errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.splitlines() if r.returncode in (0, 1) else None


def named_saves(root: Path, run: str) -> set[str] | None:
    """Every save (u00040) that a tracked file about this run folder names, or a small .json in the folder. None if it can't be told."""
    top = "/".join(run.split("/")[:3])
    folder = run_folder(run) or ""
    num = re.match(r"\d{3}(?!\d)", folder)
    files = grep(root, "-lF", "-e", folder, "--", ".", *NO_NOTES)
    if files is None:
        return None
    out, about = set(), [f":(literal){f}" for f in files] + ([f"*{num[0]}*"] if num else [])
    for i in range(0, len(about), 200):
        got = grep(root, "-hoE", r"u[0-9]{5,6}", "--", *about[i:i + 200], *NO_NOTES)
        if got is None:
            return None
        out |= set(got)
    try:
        for f in (root / top).rglob("*.json"):
            if f.is_file() and f.stat().st_size < 2 ** 20:
                out |= set(re.findall(r"u\d{5,6}", f.read_text(errors="replace")))
    except OSError:
        return None
    return out


def find_saves(root: Path, disk: Disk, g: Guard, memo: dict[str, Any], tick: Callable[[], None]) -> tuple[list[Item], list[Item]]:
    go, doubt = [], []
    safe = backed_up(root)
    by: dict[str, list[str]] = {}
    for s in disk.saves:
        by.setdefault(s.rsplit("/", 2)[0], []).append(s)
    for run, saves in sorted(by.items()):
        exp, why = g.experiment(run)
        final = f"{run}/final.pt"
        if not why and not (root / final).is_file():
            why = "the run has no final network beside them"
        if not why:
            key = f"{final} {g.stamp(final)}"
            try:
                memo[key] = memo.get(key) or sha256(root / final, tick)
                why = None if memo[key] in safe else "its final network isn't in an index of backed-up networks"
            except OSError as exc:
                why = f"its final network can't be read: {exc.strerror}"
        named = set() if why else named_saves(root, run)
        for s in sorted(saves):
            short = s.rsplit("/", 1)[1].rsplit(".", 1)[0]
            w = why or ("can't tell whether a file names it" if named is None else "a tracked file or the run's own records name it" if short in named else None)
            try:
                size = disk_bytes((root / s).lstat())
            except OSError:
                continue
            (doubt if w else go).append(Item("save", s, size, w or "in-between save; the final network is kept and backed up", exp))
    return go, doubt


def same_as_archive(root: Path, archive: str, copy: str, tick: Callable[[], None]) -> bool:
    """Is every file of the copy in the archive, with the same bytes?"""
    top = root / copy
    try:
        if archive.endswith(".gz") and not archive.endswith(".tar.gz"):
            if not top.is_file():
                return False
            with gzip.open(root / archive) as a, top.open("rb") as b:
                while True:
                    tick()
                    x, y = a.read(2 ** 20), b.read(2 ** 20)
                    if x != y:
                        return False
                    if not x:
                        return True
        if not top.is_dir():
            return False
        left = {f[len(copy) + 1:]: f for f in tree(root, copy, tick)[0]}
        if not left:
            return False

        def check(name: str, size: int, fh) -> bool:
            name = os.path.normpath(name)
            f = left.get(name) or left.get(name.split("/", 1)[-1] if name.startswith(top.name + "/") else "")
            if f is None:
                return True
            if (root / f).stat().st_size != size:
                return False
            h = hashlib.sha256()
            for b in iter(lambda: fh.read(2 ** 20), b""):
                h.update(b)
                tick()
            if h.hexdigest() != sha256(root / f, tick):
                return False
            left.pop(f[len(copy) + 1:])
            return True
        if archive.endswith(".zip"):
            with zipfile.ZipFile(root / archive) as z:
                for i in z.infolist():
                    if not i.is_dir() and not check(i.filename, i.file_size, z.open(i)):
                        return False
        else:
            with tarfile.open(root / archive) as t:
                for m in t:
                    tick()
                    if m.isreg() and not check(m.name, m.size, t.extractfile(m)):
                        return False
        return not left
    except (OSError, EOFError, ValueError, tarfile.TarError, zipfile.BadZipFile, zlib.error, RuntimeError, NotImplementedError):
        return False


def find_unpacked(root: Path, disk: Disk, g: Guard, temp: list[str], memo: dict[str, Any], tick: Callable[[], None]) -> tuple[list[Item], list[Item]]:
    go, doubt = [], []
    for a in sorted(disk.archives):
        copy = ARCHIVE.match(a)[1]
        # an archive that may go itself one day is no safe copy
        if SHAPE["box"].fullmatch(a) or any(related(a, t) for t in temp) or not os.path.lexists(root / copy):
            continue
        try:
            _files, size, newest = tree(root, copy, tick)
        except (OSError, ValueError):
            continue
        if size < MIN_BYTES["unpacked"]:
            continue
        exp, why = g.experiment(copy)
        if not why:
            by = grep(root, "-lF", "-e", copy.split("/", 1)[1], "--", ".", ":!*.md", *NO_NOTES)
            why = "can't tell whether a tracked file names it" if by is None else f"{by[0]} names it" if by else None
        it = Item("unpacked", copy, size, why or "", exp, archive=a, stamp=g.stamp(a))
        if not why and g.refuses(it) is None:
            key = f"{a} {it.stamp} differs from {newest} {size}"
            if key not in memo and not same_as_archive(root, a, copy, tick):
                memo[key] = True                          # not to be compared again until one of them changes
            if key in memo:
                why = f"differs from {os.path.basename(a)}"
        it.why = why or f"the same files are in {os.path.basename(a)}"
        (doubt if why else go).append(it)
    return go, doubt


def is_cache(root: Path, rel: str, files: list[str]) -> bool:
    name = rel.rsplit("/", 1)[-1]
    if name == "__pycache__":
        return all(re.search(r"\.pyc(\.\d+)?$", f) for f in files)
    if name in CACHE_DIRS:
        return (root / rel / "CACHEDIR.TAG").exists()
    return go_cache(root / rel) and all(re.match(r"([0-9a-f]{2}/[0-9a-f]{64}-[ad]$|(README|trim\.txt|testexpire\.txt|CACHEDIR\.TAG)$|fuzz/)", f[len(rel) + 1:]) for f in files)


def find_caches(root: Path, disk: Disk, tick: Callable[[], None]) -> list[Item]:
    out = []
    for c in disk.caches:
        try:
            files, size, _ = tree(root, c, tick)
        except (OSError, ValueError):
            continue
        if size >= MIN_BYTES["cache"] and is_cache(root, c, files):
            out.append(Item("cache", c, size, "a cache; programs fill it again"))
    return out


def scan(root: Path, queue: Path, tick: Callable[[], None] = lambda: None, opened: Callable[[], set[str] | None] = open_files,
         now: float | None = None, memo: dict[str, Any] | None = None) -> tuple[Result, Guard]:
    """Everything that may go and everything doubtful. Only looks. `memo` holds slow answers from earlier sweeps."""
    memo = {} if memo is None else memo
    root, now = Path(root), time.time() if now is None else now
    disk = walk(root, tick)
    g = Guard(root, queue, disk, opened, now)
    res = Result()
    cands: list[Item] = []
    old = cleanup.scan(root, queue)
    for c in old.candidates:
        cands.append(Item(c.kind, c.rel(root), c.bytes, "build output of a finished experiment", c.exp_id, [str(f.relative_to(root)) for f in c.files]))
    tick()
    numbered = {c.path for c in cands} | {k.path for k in old.kept}
    for d, _br in cleanup._worktrees(root):
        rel = str(d.relative_to(root))
        if rel not in numbered and (d / ".git").is_file():
            why = cleanup.worktree_safe(d)
            res.doubtful.append(Item("worktree", rel, disk.groups.get(rel, 0), why or "clean and pushed, but it belongs to no finished experiment"))
    for k in old.kept:
        if k.path in disk.groups and (root / k.path / ".git").exists():
            res.doubtful.append(Item("worktree", k.path, disk.groups[k.path], k.reason, k.exp_id))
    jobs = load_history(queue)["jobs"]
    go, doubt = find_temp(root, jobs, g)
    cands += go
    res.doubtful += doubt
    go, doubt = find_saves(root, disk, g, memo, tick)
    cands += go
    res.doubtful += doubt
    go, doubt = find_unpacked(root, disk, g, [t for j in jobs for t in strings(j.get("temp"))], memo, tick)
    cands += go + find_caches(root, disk, tick)
    res.doubtful += doubt
    for it in cands:
        tick()
        why = g.refuses(it)
        if why:
            it.why = why
            res.doubtful.append(it)
        elif not any(it is not o and it.path.startswith(o.path + "/") for o in res.go):
            res.go.append(it)
    def on_purpose(name: str) -> bool:
        return any(related(name, p) and len(p.split("/")) <= len(name.split("/")) for p, _ in g.keep)
    res.doubtful = [i for i in res.doubtful if not (i.kind == "worktree" and on_purpose(i.path))]
    # what is big and nothing explains
    known = [*res.go, *res.doubtful]
    for name, size in sorted(disk.groups.items(), key=lambda x: -x[1]):
        rest = size - sum(k.bytes for k in known if k.path == name or k.path.startswith(name + "/"))
        if rest >= BIG and name != ".git" and not name.startswith((OWN, "queue-src")):
            stay = on_purpose(name)
            if not stay:
                folder = run_folder(name)
                stay = "a job that isn't finished names it" if folder and g.named.word(folder) else None
            if not stay:
                res.doubtful.append(Item("other", name, rest, "big, and no rule covers it"))
    return res, g


# ---- removing ---------------------------------------------------------------------------------------------------------------------
class Sweeper:
    def __init__(self, root: Path, queue: Path, out: Callable[[str], None] = print, busy: Callable[[], str | None] | None = None,
                 opened: Callable[[], set[str] | None] = open_files):
        self.root, self.queue, self.out, self.opened = Path(root), queue, out, opened
        self.own = self.root / OWN
        self.busy = busy or (lambda: in_the_way(self.root, self.queue))
        self._looked = -1e18

    def tick(self) -> None:
        if time.monotonic() - self._looked < CHECK_S:
            return
        cfg = cleanup.cleanup_config(self.queue)
        why = None if cfg["enabled"] else "switched off"
        why = why or self.busy()
        self._looked = time.monotonic()
        if why:
            raise MakeWay(why)

    def log(self, **ev: Any) -> None:
        self.own.mkdir(parents=True, exist_ok=True)
        with (self.own / "cleanup_log.jsonl").open("a") as fh:
            fh.write(json.dumps({"utc": utc_now(), **ev}) + "\n")

    def remove(self, it: Item, g: Guard) -> bool:
        """Move one thing to the bin. Everything is asked again first; what jobs and records say once more with the queue's lock held,
        so that no job can come in between. The slow questions come before the lock: the scheduler may be waiting for it."""
        if in_test_mode() and is_live_path(self.root):
            raise RuntimeError("a test may not remove live files")
        g.look_again()
        g.refresh()
        why = g.refuses(it)
        if not why:
            stamps = {rel: g.stamp(rel) for rel in it.parts()}
            with file_lock(self.queue.with_name(self.queue.name + ".lock")):
                cfg = cleanup.cleanup_config(self.queue)
                if not (cfg["enabled"] and cfg["apply"] and it.kind in cfg["kinds"]):
                    return False
                g.refresh()
                why = next((x for rel in it.parts() for x in [g.odd(it, rel) or g.wants(it.kind, rel, it.exp_id) or
                                                             (None if g.stamp(rel) == stamps[rel] else "it changed just now")] if x), None)
                if not why:
                    return self.to_bin(it)
        self.log(event="kept", kind=it.kind, path=it.path, why=why)
        return False

    def to_bin(self, it: Item) -> str:
        """Its number in the bin, or "" if it had to stay."""
        n, stamp = 0, time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        while (self.own / "bin" / f"{stamp}-{n}").exists():
            n += 1
        to = self.own / "bin" / f"{stamp}-{n}"
        to.mkdir(parents=True)
        with self.leaving(to, 5.0):                    # nobody takes it out before all of it is in
            # what it is comes first, so that nothing can lie in the bin without a record
            atomic_write(to / "item.json", json.dumps({"kind": it.kind, "exp_id": it.exp_id, "path": it.path, "paths": it.parts(), "bytes": it.bytes, "asked": it.asked, "tree": it.tree}))
            self.log(event="binned", id=to.name, kind=it.kind, path=it.path, bytes=it.bytes, why=it.why)
            for rel in it.parts():
                dst = to / "files" / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if it.kind == "worktree":
                    if not self.move_worktree(self.root / rel, dst):
                        if not os.path.lexists(dst):               # git may fail after it moved the folder: then it stays here, on record
                            shutil.rmtree(to)
                        return ""
                else:
                    os.rename(self.root / rel, dst)
        return to.name

    def bin_asked(self, rel: str, tree: str = "") -> str:
        """Put one old worktree in the bin because it was named for removal, whatever the rules say about its name. It must still hold nothing that
        would be lost, and nothing may use it. Its number in the bin; raises ValueError with the reason if it stays."""
        wt = self.root / rel
        if not re.fullmatch(r"(gorge/)?wt-[A-Za-z0-9-]+", rel) or wt.name not in os.listdir(wt.parent) or wt.is_symlink() or not (wt / ".git").is_file() or not git_marks(wt):
            raise ValueError(f"{rel} is no worktree of the project")
        disk = walk(self.root, self.tick)
        g = Guard(self.root, self.queue, disk, self.opened, time.time())
        real = os.path.realpath(wt)
        why = self.busy() or named_by_job(g.named, rel) or self.leads_to(g, rel) or safe_or_known(wt, tree)
        if not why and (g.opened is None or any(o == real or o.startswith(real + "/") for o in g.opened)):
            why = "a program has it open, or that can't be told"
        if not why and any(time.time() - p.lstat().st_mtime < SETTLED_S for p in wt.rglob("*") if p != wt / ".git" and not p.is_dir()):
            why = "a file in it was changed in the last day"
        if not why and not all(os.path.realpath(p).startswith(os.path.realpath(self.root) + "/") for p in git_marks(wt)):
            why = "its repository is outside the project folder"
        got = ""
        if not why:
            with file_lock(self.queue.with_name(self.queue.name + ".lock")):
                g.refresh()
                why = named_by_job(g.named, rel)
                if not why:
                    got = self.to_bin(Item("worktree", rel, disk.groups.get(rel, 0), "named for removal", asked=True, tree=tree))
                    why = None if got else "git could not move it"
        if why:
            raise ValueError(f"{rel} stays: {why}")
        return got

    def move_worktree(self, src: Path, dst: Path) -> bool:
        r = subprocess.run(["git", "worktree", "move", str(src), str(dst)], cwd=src, capture_output=True, text=True, timeout=60)
        if r.returncode:
            self.log(event="failed", kind="worktree", path=str(src.name), why=r.stderr.strip()[:200])
        return r.returncode == 0

    def item(self, d: Path) -> dict:
        try:
            it = json.loads((d / "item.json").read_text())
            return it if isinstance(it.get("paths"), list) else {}
        except (OSError, ValueError, AttributeError):
            return {}

    @contextlib.contextmanager
    def leaving(self, d: Path, wait_s: float = 0.0):
        """Held on one bin folder while it is filled or leaves, back or for good, so that these can't mix. Raises ValueError if it is gone or taken:
        the scheduler must never wait for a long deletion."""
        try:
            fd = os.open(d, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError:
            raise ValueError(f"no {d.name} in the bin") from None
        try:
            end = time.monotonic() + wait_s
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= end:
                        raise ValueError(f"{d.name} is on its way in or out of the bin") from None
                    time.sleep(0.05)
            try:
                same = os.path.samestat(os.fstat(fd), os.stat(d, follow_symlinks=False))
            except FileNotFoundError:
                same = False
            if not same:                              # gone meanwhile; its name may even be in use again
                raise ValueError(f"no {d.name} in the bin")
            yield
        finally:
            os.close(fd)

    def empty(self, d: Path) -> int:
        """Delete one bin folder for good. Links in it are removed, never followed."""
        self.check_bin(d)
        try:
            with self.leaving(d):
                return self._empty(d)
        except ValueError:
            return 0

    def check_bin(self, d: Path) -> None:
        if d.parent != self.own / "bin" or not BIN_ID.fullmatch(d.name) or d.is_symlink() or os.path.realpath(d) != os.path.join(os.path.realpath(self.root), OWN, "bin", d.name):
            raise RuntimeError(f"{d} is not one of the bin's folders")

    def git_step(self, wt: Path, *args: str) -> str | None:
        """Run git in a worktree. None, or what went wrong."""
        try:
            r = subprocess.run(["git", *args], cwd=wt, capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.SubprocessError) as exc:
            return str(exc)[:200]
        return (r.stderr.strip()[:200] or "git failed") if r.returncode else None

    def _empty(self, d: Path) -> int:
        it = self.item(d)
        size = sum(disk_bytes(f.lstat()) for f in d.rglob("*") if f.is_file() and not f.is_symlink())

        def mark(on: bool) -> None:        # the Mac may go down in the middle: what is left then must never go back as if it were whole
            atomic_write(d / "item.json", json.dumps({**it, "deleting": on}))
        try:
            if it.get("kind") == "worktree" and not it.get("deleting"):
                wt = d / "files" / it["path"]
                if wt.exists():                 # git takes it away, after its own check that nothing would be lost; never --force
                    why = safe_or_known(wt, it.get("tree") or "")
                    if not why:
                        mark(True)
                        if it.get("tree"):              # known, so not lost; git removes only a clean one
                            why = self.git_step(wt, "reset", "-q", "--hard", "HEAD")
                    r = None if why else subprocess.run(["git", "-c", "status.showUntrackedFiles=all", "worktree", "remove", str(wt)], cwd=wt, capture_output=True, text=True, timeout=900)
                    if why or r.returncode:
                        why = why or r.stderr.strip()[:200]
                        if self.item(d).get("deleting") and not half_gone(wt):
                            if it.get("tree"):          # as it was, so that it can still go back
                                bad = self.git_step(wt, "read-tree", "--reset", "-u", it["tree"])
                                why += f"; its staged files didn't come back either: {bad}" if bad else ""
                            mark(False)
                        self.log(event="failed", id=d.name, why=why)
                        return 0
            mark(True)
            if (d / "files").exists():
                shutil.rmtree(d / "files")             # the record goes last
            shutil.rmtree(d)
        except (OSError, subprocess.SubprocessError) as exc:
            self.log(event="failed", id=d.name, why=str(exc)[:200])
            return 0
        self.log(event="deleted", id=d.name, path=it.get("path"), bytes=size)
        return size

    def bin(self) -> list[Path]:
        b = self.own / "bin"
        return sorted(d for d in b.iterdir() if BIN_ID.fullmatch(d.name) and d.is_dir() and not d.is_symlink()) if b.is_dir() else []

    def empty_old(self, g: Guard) -> int:
        """What has been in the bin for a day goes for good, the oldest sooner if the disk is nearly full. What somebody needs by now goes back."""
        freed = 0
        for d in self.bin():
            self.tick()
            cfg, it = cleanup.cleanup_config(self.queue), self.item(d)
            if not (cfg["enabled"] and cfg["apply"]):
                break
            if not (cfg["kinds"] or it.get("asked")):
                continue
            if not it:
                self.log(event="failed", id=d.name, why="no record of what it is: left in the bin")
                continue
            if it.get("deleting"):                      # cut off in the middle last time
                freed += self.empty(d)
                continue
            g.refresh()
            wants = (lambda rel: named_by_job(g.named, rel)) if it.get("asked") else (lambda rel: g.wants(it["kind"], rel, it["exp_id"]))
            why = next((x for rel in it["paths"] for x in [wants(rel) or self.leads_to(g, rel)] if x), None)
            if why:
                try:
                    self.restore(d.name, why)
                except (OSError, ValueError) as exc:
                    self.log(event="failed", id=d.name, why=f"needed again ({why}), but: {exc}"[:300])
                continue
            binned = calendar.timegm(time.strptime(d.name.split("-")[0], "%Y%m%dT%H%M%S"))
            age = time.time() - binned
            if age >= cfg["bin_h"] * 3600 or not it.get("asked") and age >= HURRY_S and short_of_disk(self.root, self.queue):
                freed += self.empty(d)
        return freed

    def leads_to(self, g: Guard, rel: str) -> str | None:
        """A link that was made just before the file went, and leads nowhere now."""
        was = os.path.join(os.path.realpath(self.root), rel)
        link = link_to(g.disk, was, rel)
        return f"{link} is a link to it" if link else None

    def sweep(self, why: str = "by hand") -> dict | None:
        """One whole sweep. None if another one is running."""
        self.own.mkdir(parents=True, exist_ok=True)
        with (self.own / "sweep.lock").open("w") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return None
            t0, st, cfg = time.time(), read_state(self.root), cleanup.cleanup_config(self.queue)
            new: dict[str, Any] = {"utc": utc_now(), "why": why, "deletes": cfg["kinds"] if cfg["apply"] else [], "removed": {}, "removed_bytes": 0, "freed_bytes": 0}
            memo = self.memo()
            due = sorted((self.own / "sweep-due").glob("*")) if (self.own / "sweep-due").is_dir() else []
            try:
                self.tick()
                new["jobs"] = self.jobs_due(due, cfg)
                if why == "job" and not any(j["big"] for j in new["jobs"]):
                    for f in due:
                        f.unlink()
                    return new | {"small": True}             # nothing written worth a look: not a sweep
                res, g = scan(self.root, self.queue, self.tick, self.opened, memo=memo)
                for it in res.go:
                    self.tick()
                    if it.kind in new["deletes"] and self.remove(it, g):
                        k = new["removed"].setdefault(it.kind, {"n": 0, "bytes": 0})
                        k["n"] += 1
                        k["bytes"] += it.bytes
                        new["removed_bytes"] += it.bytes
                new["freed_bytes"] += self.empty_old(g)
                new |= {"could_go": by_kind([i for i in res.go if i.kind not in new["deletes"]]), "doubtful": by_kind(res.doubtful),
                        "bin_bytes": sum(disk_bytes(f.lstat()) for d in self.bin() for f in d.rglob("*") if f.is_file()),
                        "free_gb": round(hostmem.probe_disk(self.root)[0], 1), "go_cache_bytes": self.go_cache((st.get("last") or {}).get("go_cache_bytes")), "took_s": round(time.time() - t0)}
                atomic_write(self.own / "sweep_list.json", json.dumps({"utc": new["utc"], "go": [vars(i) for i in res.go], "doubtful": [vars(i) for i in res.doubtful]}, indent=1))
                if cfg["records"] and why != "job":
                    new["records"] = self.tidy_records()
                for f in due:
                    f.unlink()
                st = {"last": new, "last_ts": time.time()}
                self.log(event="sweep", **{k: v for k, v in new.items() if k != "utc"})
            except MakeWay as exc:
                st |= {"stopped": {"utc": utc_now(), "why": str(exc)}}
                if new["removed_bytes"] or new["freed_bytes"]:
                    self.log(event="stopped early", why=str(exc), removed=new["removed"], freed_bytes=new["freed_bytes"])
                new["stopped"] = str(exc)
            except Exception as exc:
                atomic_write(self.own / "sweep.json", json.dumps(st | {"error": {"utc": utc_now(), "why": f"{type(exc).__name__}: {exc}"[:300]}}, indent=1))
                self.log(event="error", why=repr(exc)[:300])
                raise
            finally:
                atomic_write(self.own / "sweep_memo.json", json.dumps(dict(list(memo.items())[-2000:])))
            atomic_write(self.own / "sweep.json", json.dumps(st, indent=1))
            return new

    def tidy_records(self) -> str:
        """Move closed jobs and old rows of LOCKS.tsv to their archives. Trouble there is reported and stops nothing else."""
        from expq.archive import archive_jobs
        from expq.locks import rotate_locks
        if in_test_mode() and is_live_path(self.root):
            raise RuntimeError("a test may not change live records")
        said = []
        for what in (lambda: archive_jobs(self.queue, self.root, apply=True),
                     lambda: f"{rotate_locks(self.root / 'experiments/LOCKS.tsv', self.root / 'experiments/.audit.lock', apply=True)} old locks archived"):
            try:
                said.append(what())
            except (OSError, ValueError, KeyError) as exc:
                said.append(f"not archived: {type(exc).__name__}: {exc}"[:200])
        return "; ".join(said)

    def go_cache(self, before: int | None) -> int | None:
        """Its size now, or the last one known if the sweep has to make way: the rest of the sweep is done by then."""
        try:
            return go_cache_bytes(self.tick)
        except MakeWay:
            return before

    def memo(self) -> dict[str, Any]:
        try:
            m = json.loads((self.own / "sweep_memo.json").read_text())
            return m if isinstance(m, dict) else {}
        except (OSError, ValueError):
            return {}

    def jobs_due(self, due: Iterable[Path], cfg: dict) -> list[dict]:
        """What each job that just ended had written, and whether that is a lot."""
        jobs, out = {j["id"]: j for j in load_history(self.queue)["jobs"]}, []
        for f in due:
            j = jobs.get(f.name)
            top = job_folder(j) if j else None
            if not top:
                continue
            start = cleanup.utc_ts(j.get("started_utc")) or 0.0
            wrote, big = 0, []
            for dp, _dirs, files in os.walk(self.root / top):
                self.tick()
                for x in files:
                    try:
                        s = os.lstat(os.path.join(dp, x))
                    except OSError:
                        continue
                    if max(s.st_mtime, s.st_ctime) >= start:
                        wrote += disk_bytes(s)
                        big.append((disk_bytes(s), os.path.relpath(os.path.join(dp, x), self.root)))
            out.append({"id": f.name, "bytes": wrote, "big": bool(j.get("temp")) or wrote >= cfg["after_job_gb"] * 1e9,
                        "largest": [{"path": p, "bytes": b} for b, p in sorted(big, reverse=True)[:3]]})
        return out

    def restore(self, bid: str, why: str = "by hand") -> list[str]:
        """Put a bin folder's files back where they were. Never over something that is there."""
        d = self.own / "bin" / bid
        if d not in self.bin():
            raise ValueError(f"no {bid} in the bin")
        with self.leaving(d, 5.0):
            return self._restore(bid, why)

    def _restore(self, bid: str, why: str) -> list[str]:
        d = self.own / "bin" / bid
        it = self.item(d) if d in self.bin() else {}
        if not it:
            raise ValueError(f"no {bid} in the bin")
        if it.get("deleting"):
            raise ValueError(f"{bid} is half deleted already")
        paths = [p for p in it["paths"] if os.path.lexists(d / "files" / p)]
        there = [p for p in paths if os.path.lexists(self.root / p)]
        if there:
            raise ValueError("something is there again already: " + ", ".join(there)[:200])
        self.log(event="restored", id=bid, paths=paths, why=why)
        for p in paths:
            (self.root / p).parent.mkdir(parents=True, exist_ok=True)
            if it["kind"] == "worktree":
                if not self.move_worktree(d / "files" / p, self.root / p):
                    raise ValueError("git could not move the worktree back")
            else:
                os.rename(d / "files" / p, self.root / p)
        left = [f for _dp, _dirs, fs in os.walk(d / "files") for f in fs if f != ".DS_Store"]
        if left:
            raise ValueError(f"{len(left)} files that {bid}'s record doesn't name stay in the bin")
        shutil.rmtree(d)
        return paths


def link_to(disk: Disk, real: str, rel: str) -> str | None:
    """A link that leads to this path or into it, other than its own ones, there or in the bin."""
    own = re.compile(rf"({re.escape(OWN)}/bin/[^/]+/files/)?{re.escape(rel)}/")
    return next((s for to, srcs in disk.links.items() if to == real or to.startswith(real + "/") for s in srcs if not own.match(s)), None)


def named_by_job(named: Named, rel: str) -> str | None:
    """Does an unfinished job name this very path or its name? (Its number alone doesn't count: it was named itself.)"""
    return named.why("temp", rel) or ("a job that isn't finished names it" if named.word(rel.rsplit("/", 1)[-1]) else None)


def safe_or_known(wt: Path, tree: str) -> str | None:
    """None if removing this worktree loses nothing: it is clean and pushed, or what it holds uncommitted is exactly the given tree."""
    why = cleanup.worktree_safe(wt)
    if not tree or why != "worktree has uncommitted changes":
        return why
    try:
        now, loose = cleanup._git(["write-tree"], wt), cleanup._git(["status", "--porcelain", "--untracked-files=all"], wt)
        pushed = cleanup._git(["branch", "-r", "--contains", "HEAD"], wt)
    except (OSError, subprocess.SubprocessError) as exc:
        return f"git check failed: {exc}"
    if now.returncode or loose.returncode:
        return "git check failed"
    odd = [ln for ln in loose.stdout.splitlines() if ln[1] != " "]
    if odd:
        return f"it has changes that aren't staged, or new files: {'; '.join(odd[:3])}"
    if now.stdout.strip() != tree:
        return f"its staged files are not the ones that were checked: tree {now.stdout.strip()}, not {tree}"
    return None if pushed.returncode == 0 and pushed.stdout.strip() else "branch not pushed to any remote"


def half_gone(wt: Path) -> bool:
    """Did git stop in the middle of removing this worktree? Then its record in the repository is gone, or tracked files are missing and
    nothing in it is new or changed."""
    if not (wt / ".git").exists():
        return True
    try:
        if (wt / ".git").is_file():
            m = re.match(r"gitdir: (.+)", (wt / ".git").read_text())
            if m and not (wt / m[1].strip()).exists():
                return True
        r = cleanup._git(["status", "--porcelain", "--untracked-files=all"], wt)
    except (OSError, subprocess.SubprocessError):
        return False
    lines = r.stdout.splitlines()
    return r.returncode == 0 and bool(lines) and all(ln.startswith(" D ") for ln in lines)


def go_cache_bytes(tick: Callable[[], None] = lambda: None) -> int | None:
    """Size of Go's build cache in the home folder. Only measured, never emptied: it is outside the project folder."""
    home = Path.home()
    d = next((p for p in (home / "Library/Caches/go-build", home / ".cache/go-build") if p.is_dir()), None)
    if d is None:
        return None
    size, todo = 0, [str(d)]
    while todo:
        tick()
        try:
            with os.scandir(todo.pop()) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        todo.append(e.path)
                    else:
                        size += e.stat(follow_symlinks=False).st_blocks * 512
        except OSError:             # Go is tidying it, or it can't be read
            continue
    return size


def short_of_disk(root: Path, queue: Path) -> bool:
    guard = hostmem.GuardConfig.from_dict((load_queue(queue).get("defaults") or {}).get("memguard"))
    free, frac = hostmem.probe_disk(root)
    return free < guard.hold_disk_gb + 3 or frac < guard.hold_disk_frac + 0.01


def by_kind(items: Iterable[Item]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for i in items:
        k = out.setdefault(i.kind, {"n": 0, "bytes": 0})
        k["n"] += 1
        k["bytes"] += i.bytes
    return out


def read_state(root: Path) -> dict:
    try:
        st = json.loads((Path(root) / OWN / "sweep.json").read_text())
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def read_log(root: Path) -> list[dict]:
    out = []
    for ln in cleanup._read(Path(root) / OWN / "cleanup_log.jsonl").splitlines():
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out


# ---- the scheduler's side ----------------------------------------------------------------------------------------------------------
def note_end(root: Path, job: dict) -> None:
    """A job ended: the next sweep looks at what it wrote."""
    if job_folder(job) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", job["id"]):
        d = Path(root) / OWN / "sweep-due"
        d.mkdir(parents=True, exist_ok=True)
        (d / job["id"]).touch()


def put_back(root: Path, wants: Callable[[str, str], str | None], out: Callable[[str], None] = print,
             asked: Callable[[str], str | None] | None = None) -> list[str]:
    """Take everything out of the bin that wants(kind, path) gives a reason for; for what was named for removal, asked(path) if given. What
    can't be put back is said and left there."""
    s, back = Sweeper(root, Path(root) / "experiments/QUEUE.json"), []
    for d in s.bin():
        it = s.item(d)
        why = next((w for rel in it.get("paths", []) for w in [asked(rel) if asked and it.get("asked") else wants(it["kind"], rel)] if w), None)
        if why:
            try:
                back += s.restore(d.name, why)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                out(f"couldn't take {it.get('path')} out of the clean-up's bin: {exc}")
    return back


def put_back_path(root: Path, rel: str) -> list[str]:
    """A submitted job needs this file or folder: what the bin holds of it goes back."""
    return put_back(root, lambda _kind, p: "a new job needs it" if related(p, rel) else None, lambda m: None)


def put_back_for(root: Path, job: dict, out: Callable[[str], None]) -> list[str]:
    """A job is about to start: what it names goes back."""
    if not Sweeper(root, Path()).bin():
        return []
    named = Named(Path(root), [job])
    return put_back(root, named.why, out, lambda rel: named_by_job(named, rel))


def due(root: Path, queue: Path, cfg: dict, now: float) -> str | None:
    """Why a sweep should start, or None."""
    if not cfg["enabled"]:
        return None
    st = read_state(root)
    if 0 <= now - (cleanup.utc_ts((st.get("error") or {}).get("utc")) or 0) < 3600:
        return None
    if not 0 <= now - st.get("last_ts", 0) < cfg["interval_s"]:          # a date in the future: the clock was changed
        return "timer"
    if now - st.get("last_ts", 0) >= 3600 and (Path(root) / OWN / "bin").is_dir() and any((Path(root) / OWN / "bin").iterdir()) and short_of_disk(root, queue):
        return "disk"
    d = Path(root) / OWN / "sweep-due"
    return "job" if d.is_dir() and any(d.iterdir()) else None


def start(root: Path, queue: Path, why: str) -> subprocess.Popen:
    """A process of its own, last in line for processor and disk."""
    low = ["/usr/sbin/taskpolicy", "-b"] if os.path.exists("/usr/sbin/taskpolicy") else []
    own = Path(root) / OWN
    own.mkdir(parents=True, exist_ok=True)
    with (own / "sweep.out").open("w") as log:
        return subprocess.Popen(["nice", "-n", "19", *low, sys.executable, str(Path(__file__).resolve()), "run", "--root", str(root), "--queue", str(queue),
                                 "--why", why], cwd=root, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)


def report(res: Result, root: Path, cfg: dict, long: bool = False) -> str:
    lines = []
    for title, items in (("May go", res.go), ("Doubtful: stays, unless someone decides otherwise", res.doubtful)):
        lines.append(f"{title}: {human(sum(i.bytes for i in items))}")
        for k, v in sorted(by_kind(items).items(), key=lambda x: -x[1]["bytes"]):
            mark = "" if items is not res.go else "  [deleted by sweeps]" if cfg["apply"] and cfg["enabled"] and k in cfg["kinds"] else "  [only listed]"
            lines.append(f"  {k:10s} {human(v['bytes']):>9s}  {v['n']} items{mark}")
        shown = sorted(items, key=lambda i: -i.bytes)
        for i in shown if long else shown[:40]:
            lines.append(f"    {human(i.bytes):>9s}  {i.kind:10s} {i.path}: {i.why}")
        if len(shown) > 40 and not long:
            lines.append(f"    ... and {len(shown) - 40} smaller ones (--long shows them)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Clear out files nobody needs any more.")
    ap.add_argument("do", choices=("list", "run", "restore", "bin"))
    ap.add_argument("id", nargs="?")
    ap.add_argument("--tree", default="", help="bin: the git tree its uncommitted files must be")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    ap.add_argument("--queue", type=Path)
    ap.add_argument("--why", default="by hand")
    ap.add_argument("--long", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    root = Path(os.path.realpath(a.root.expanduser()))
    queue = a.queue or root / "experiments/QUEUE.json"
    if a.do == "list":
        res, _ = scan(root, queue)
        print(json.dumps({"go": [vars(i) for i in res.go], "doubtful": [vars(i) for i in res.doubtful]}) if a.json else report(res, root, cleanup.cleanup_config(queue), a.long))
        size = None if a.json else go_cache_bytes()
        if size is not None:
            print(f"Go's build cache, outside the project folder, so never touched: {human(size)}")
        return 0
    s = Sweeper(root, queue)
    if a.do == "bin":
        try:
            got = s.bin_asked(a.id or "", a.tree)
        except (ValueError, MakeWay, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            print(str(exc) or f"{a.id} stays: {type(exc).__name__}", file=sys.stderr)
            return 1
        print(f"{a.id} is in the bin as {got}")
        return 0
    if a.do == "restore":
        print("\n".join(s.restore(a.id or "")))
        return 0
    print(json.dumps(s.sweep(a.why)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
