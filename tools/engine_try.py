#!/usr/bin/env python3
"""Test an engine change in small pieces while working on it. For the check before a merge use tools/engine_check.py.

    python3 tools/engine_try.py boards GORGE FILE_OR_FOLDER...
        Play small boards from data files on both engines. One build after an engine edit (about 25 s on 4 cores) serves any
        number of boards; without an edit a run takes a few seconds. A file holds scenarios (set up, plays, expected result), offer
        probes (is this play on the menu?), "refused" scenarios (an illegal choice, asked of gorge only), or one recorded game (*.repro.json).
        How to write one: tools/mh3text/kit/GUIDE.md. Examples: tools/mh3text/top/scenarios, tools/mh3text/top/offers.

    python3 tools/engine_try.py test GORGE PKG -run REGEX [go test flags]...
        One Go test after an edit, for what a board can't show: about 12 s instead of 38 (./dirac) or 56 (./engine/rules), because only the
        test files it needs are compiled, without optimising and without vet. For working on a fix, not evidence for the hand-over: that
        is "change". It can't see that another test file no longer compiles, that vet objects, or that a package which only the
        left-out test files import would have registered something at its start.

    python3 tools/engine_try.py kfuzz [-o FILE] [--tags TAGS] GORGE [any kfuzz flag]...
        Build the random-game program after an edit and run it with these flags, in GORGE: 16 s of building instead of 24, because the
        two largest packages aren't optimised. Games play about 1.3 times slower, also against -game-timeout, so for more than some 30 s
        of games build it as usual.
        For replaying one game or a few. With no flags it only builds; -o keeps the program.

    python3 tools/engine_try.py change GORGE [--card NAME]... [--boards PATH]... [--tests REGEX]... [--handoff] [--base REF] [--plan]
        Everything worth running for the change in GORGE (against --base, default: where it left top/main, or gorge/claude/arena-next for an old engine branch):
        all boards we have, the changed tests, the recorded games whose decks hold a card the change names, the standing tests of
        tools/engine_try_always.txt, and random games with
        those cards, dirac against gorge. --card adds a card or, for a mechanic, one of its cards. --plan prints the choice
        and runs nothing. --handoff, once before the change is handed over, adds all of ./dirac and the quick static tests; of
        engine/rules it then compiles only what those need, and type-checks and vets the other test files.

    python3 tools/engine_try.py known GORGE [--base REF] [--forget REGEX]
        The failures already proved to be on the base.

A failing board, test or game is tried once on the base. The answer is kept for every thread, by base commit, in the project's
shared folder (engine-known/), so no failure is proved old twice. It counts as old only if it says the same thing there. A board the
change itself adds or edits must simply pass. If an answer looks wrong, `known GORGE --forget REGEX` has it tried again.
Nothing here replaces the check before a merge: no refusals or stalls are set beside the base's, only games that go wrong.

Exit 0: nothing new. 1: something new, or something that did not run. 2: the tool itself could not run.
"""
import argparse
import collections
import concurrent.futures
import contextlib
import csv
import fcntl
import gzip
import hashlib
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "tools/mh3text")]
import card_behaviour  # noqa: E402
import check as boardcheck  # noqa: E402  (tools/mh3text/check.py)
import engine_cards  # noqa: E402
import engine_check as ec  # noqa: E402

CACHE = Path(os.environ.get("ENGINE_TRY_CACHE") or Path.home() / ".cache/engine-try")
SHARED = Path("/mnt/project-files")
KNOWN = Path(os.environ.get("ENGINE_KNOWN") or (SHARED / "engine-known" if SHARED.is_dir() else CACHE / "known"))
SECONDS = ROOT / "tools/engine_try_seconds.tsv"
ALWAYS = ROOT / "tools/engine_try_always.txt"
ORACLE = "./dirac/oracle"
PROCS = os.cpu_count() or 4
REPLAY_BUDGET = 120       # seconds of recorded games per change, over all processes, by the measured times
GAMES = 100               # random games per run
STATIC = "^(TestSetHeads|TestPlayerLoopsAreClassed|TestNameUniverseReadersAreKnown)$"
SCENARIOS = ("tools/preme/faults", "tools/argentum/scenarios")
NO_MESSAGE = "no message"
SUITE = "dirac/oracle/testdata/scenbridge/scenarios"
NOTES = []                # said again at the end: skipped tests and the like
FORMAT = 2                # of an answer in engine-known/: raise when what a test "says" is written differently
WHOLE = 250               # tests of dirac/oracle one pattern may pick; the engine's own guard has the same limit
VET = True                # go vet beside building tests; "change" leaves it to --handoff
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest"}


class Stop(Exception):
    """The tool could not run (exit 2)."""


def say(text):
    print(text, flush=True)


# ---- building ---------------------------------------------------------------

def bins_for(tree):
    d = CACHE / "bin" / hashlib.sha1(str(tree).encode()).hexdigest()[:12]
    d.mkdir(parents=True, exist_ok=True)
    return d


@contextlib.contextmanager
def alone(tree):
    """One run at a time on a checkout: the programs are built into one place."""
    with open(bins_for(tree) / "lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            say(f"waiting for another engine_try on {tree}...")
            fcntl.flock(f, fcntl.LOCK_EX)
        yield


def state_of(tree):
    """The checkout's commit and a digest of everything uncommitted in it."""
    h = hashlib.sha1((ec.git(tree, "diff", "HEAD", "--binary") or "").encode())
    for f in (ec.git(tree, "ls-files", "--others", "--exclude-standard") or "").splitlines():
        h.update(f.encode() + ((tree / f).read_bytes() if (tree / f).is_file() else b""))
    return ec.git(tree, "rev-parse", "HEAD"), h.hexdigest(), bool(ec.uncommitted(tree))


def build(tree):
    """The card data and the board programs, each only as far as an edit touched it."""
    t, bins = time.time(), bins_for(tree)
    # The card scripts are pinned, so with them in place an edit asks for what `make compile-cards dirac-tables` does, no more. Its two
    # programs are built together with ours: engine_cards.py would start from the scripts again, 20 to 40 s for every edit.
    have = scripts_ref(tree) == engine_cards.make_var(tree, "FORGE_REF") and (bins / "scripts.key").exists()
    if not have:
        card_data(tree, bins / "cards.log")
    key, seen = engine_cards.key_of(tree, ["./cmd/forgec"]), bins / "scripts.key"
    try:
        boardcheck.build(tree, bins, ["./dirac/oracle/cmd/kfuzz", *(["./cmd/forgec", "./dirac/cmd/kgen"] if have else [])])
    except subprocess.CalledProcessError:
        raise Stop("the engine does not build (errors above)")
    if have:
        if seen.read_text() != key and ec.run([str(bins / "forgec"), "compile", "-dir", ".cards"], tree, bins / "forgec.log")[0]:
            raise Stop(f"the cards do not compile, see {bins / 'forgec.log'}")
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(lambda flag: ec.run([str(bins / "kgen"), flag], tree, bins / f"kgen{flag}.log")[0], ("-tables", "-synth-pools")))
        if any(codes):  # 3: it rewrote its own list of ids and has to be built again, which make does
            card_data(tree, bins / "cards.log")
            boardcheck.build(tree, bins, ["./dirac/oracle/cmd/kfuzz"])
    seen.write_text(key)
    say(f"built in {time.time() - t:.0f} s")
    return bins


def scripts_ref(tree):
    try:
        return json.loads((tree / ".cards/cards.lock").read_text())["ref"]
    except (OSError, ValueError, KeyError):
        return None


def card_data(tree, log):
    rc, out = ec.run([sys.executable, str(ROOT / "tools/engine_cards.py"), str(tree)], ROOT, log)
    if rc:
        raise Stop(f"card data failed:\n{out[-2000:]}")


# ---- boards -----------------------------------------------------------------

def kind_of(path):
    if path.name.endswith(".repro.json"):
        return "recording"
    try:
        d = json.loads(path.read_text())
    except ValueError as e:
        raise Stop(f"{path}: not JSON: {e}")
    if isinstance(d, dict) and d.get("scenarios"):
        return "refused" if "refused" in d else "scenario"
    if isinstance(d, dict) and d.get("probes"):
        return "offer"
    raise Stop(f"{path}: neither scenarios, probes nor a recorded game")


def play_boards(tree, bins, paths):
    """[(board, what is wrong or None)] for every board in the files and folders."""
    files = []
    for p in map(Path, paths):
        if not p.exists():
            raise Stop(f"no such file: {p}")
        files += sorted(p.rglob("*.json")) if p.is_dir() else [p]
    kinds = collections.defaultdict(list)
    for f in files:
        kinds[kind_of(f)].append(f.resolve())
    if not files:
        raise Stop("no board files given")
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for kind in ("scenario", "refused"):
            if not kinds[kind]:
                continue
            d = Path(tmp, kind)
            d.mkdir()
            want, idle = {}, set()
            for i, f in enumerate(kinds[kind]):
                shutil.copy(f, d / f"{i}__{f.name}")  # two folders may hold the same file name
                j = json.loads(f.read_text())
                unique(f, [s["name"] for s in j["scenarios"]])
                idle |= {f"{i}__{f.name}#{s['name']}" for s in j["scenarios"] if checks_nothing(s)}
                want |= {f"{i}__{f.name}#{s['name']}": j.get("refused", {}).get(s["name"]) for s in j["scenarios"]}
            r = subprocess.run([bins / "scenbridge", "-oracle", d, "-out", d / "r.tsv"], cwd=tree, capture_output=True, text=True)
            if not (d / "r.tsv").exists():
                raise Stop("the boards did not run:\n" + r.stderr[-2000:])
            with open(d / "r.tsv") as fh:
                rows = {x["case"].split("/", 1)[1]: x for x in csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)}
            for name, refusal in want.items():
                x, bad = rows.get(name), None
                if x is None:
                    bad = "did not run"
                elif kind == "scenario" and name in idle:
                    bad = "it expects nothing, so it can't fail: add \"expect\""
                elif kind == "refused":
                    if not refusal or refusal not in x["gorge"]:
                        bad = f"wanted a refusal holding {refusal!r}, got: {x['gorge']}"
                else:
                    said = [f"gorge: {x[c]}" for c in ("gorge", "gorge_audit") if x[c] not in ("pass", "-")]
                    if x["outcome"] != "pass":
                        note = {"harness": "this tool cannot replay it on dirac", "refuses": "dirac refuses a card in it"}.get(x["outcome"], x["outcome"])
                        said.append(f"dirac: {note} {x['detail'] or ''}".rstrip())
                    bad = " | ".join(dict.fromkeys(said)) or None
                out.append((name.split("__", 1)[1], bad))
        if kinds["offer"]:
            d, probes = new_folder(tmp, "offer"), []
            for i, f in enumerate(kinds["offer"]):
                shutil.copy(f, d / f"{i}__{f.name}")
                names = [p["name"] for p in json.loads(f.read_text())["probes"]]
                unique(f, names)
                probes += [f"{i}__{f.name}#{n}" for n in names]
            r = subprocess.run([bins / "offerprobe", d], cwd=tree, capture_output=True, text=True)
            total = re.search(r"^offerprobe: (\d+) probes, (\d+) not as the card says$", r.stdout, re.M)
            bad = offer_failures(r.stdout, probes)
            if not total or int(total[1]) != len(probes) or int(total[2]) != len(bad) or r.returncode != bool(bad):
                raise Stop("the offer probes did not run through:\n" + (r.stdout + r.stderr)[-2000:])
            out += [(n.split("__", 1)[1], " | ".join(bad.get(n, [])) or None) for n in probes]
    with concurrent.futures.ThreadPoolExecutor(PROCS) as pool:
        out += zip([f.name for f in kinds["recording"]], pool.map(lambda f: " ".join(filter(None, replay(tree, bins, f))) or None, kinds["recording"]))
    return out


def checks_nothing(scenario):
    """No expected result, and no choice or menu that the plays themselves would trip over."""
    return not scenario.get("expect") and not any(x.get(k) for x in scenario.get("steps", []) for k in ("expect", "answers", "observe"))


def changed_boards(text, before):
    """The names of the boards in a file that are not in its earlier text word for word."""
    old = [json.dumps(b, sort_keys=True) for b in boards_in(before)] if before else []
    return {b["name"] for b in boards_in(text) if json.dumps(b, sort_keys=True) not in old}


def boards_in(text):
    d = json.loads(text)
    return d.get("scenarios") or d.get("probes") or []


def unique(path, names):
    twice = sorted(n for n, k in collections.Counter(names).items() if k > 1)
    if twice:
        raise Stop(f"{path}: two boards with one name, so one would hide the other: {', '.join(twice)}")


def offer_failures(text, probes):
    """{probe: what is wrong} from offerprobe's output; names may hold any character."""
    bad = {}
    for line in re.findall(r"^(?:FAIL |ERROR)\s(.*)$", text, re.M):
        name = max((p for p in probes if line.startswith(p + ": ")), key=len, default=None)
        if name is None:
            raise Stop(f"an offer probe this tool cannot place: {line[:300]}")
        bad.setdefault(name, []).append(line[len(name) + 2:])
    return bad


def kernel_flags(recording):
    """kfuzz's flags for the card table a game was recorded on."""
    label = json.loads(Path(recording).read_text()).get("kernel") or ""
    kind, _, name = label.partition(" ")
    return {"synth": ["-synth", name], "set": ["-kernel", "fdn", "-set", name], "custom": [], "": []}.get(kind, ["-kernel", label])


def replay(tree, bins, path, extra=None):
    """(how a recorded game goes wrong, why it could not be played through); both None if the engines play it alike to its end."""
    extra = kernel_flags(path) if extra is None else extra
    try:
        r = subprocess.run([bins / "kfuzz", *extra, "-repro", path], cwd=tree, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return None, "the replay hangs (600 s)"
    text = r.stdout + r.stderr
    wrong = ec.replay_signature(r.returncode, text)
    if wrong:
        return wrong, None
    # "decisions": a shortened recording was played on past its last recorded choice for as long as kfuzz does
    if r.returncode or "repro: no divergence in " not in text or re.search(r'^repro: stall (?!"decisions")', text, re.M):
        return None, f"not played through (exit {r.returncode}): {text[-1500:]}"
    return None, None


# ---- what the base already fails ---------------------------------------------

class Known:
    """What was already tried on the base commit, one small file each, so that threads writing at once don't lose each other's."""

    def __init__(self, gorge, commit):
        self.gorge, self.commit = gorge, commit
        # in the one repository most commits leave the engine alone: the answers belong to the engine's files, not to the commit
        self.inside = ec.prefix(gorge)
        name = (self.inside and ec.git(gorge, "rev-parse", f"{commit}:./") or commit)[:12]
        self.dir = KNOWN / name
        self.top = CACHE / f"base-{name}"
        self.tree = self.top / self.inside

    def path(self, key):
        return self.dir / f"{hashlib.sha1(key.encode()).hexdigest()[:16]}.json"

    def get(self, key):
        try:
            d = json.loads(self.path(key).read_text())
            return d if d["key"] == key and d.get("format") == FORMAT else None
        except (OSError, ValueError, KeyError):
            return None

    def put(self, key, said):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path(key).with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"format": FORMAT, "key": key, "said": said, "base": self.commit, "tried": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())}, indent=1))
        tmp.replace(self.path(key))

    def all(self):
        return sorted((json.loads(p.read_text()) for p in self.dir.glob("*.json")), key=lambda d: d["key"]) if self.dir.is_dir() else []

    def checkout(self):
        if not (self.tree / "dirac").is_dir():
            say(f"  checking out the base {self.commit[:10]} to try the new failures there...")
            subprocess.run(["git", "worktree", "prune"], cwd=self.gorge)
            r = subprocess.run(["git", "worktree", "add", "--detach", str(self.top), self.commit], cwd=self.gorge, capture_output=True, text=True)
            if r.returncode:
                raise Stop(f"cannot check out the base: {r.stderr[-500:]}")
        card_data(self.tree, CACHE / "base-cards.log")
        return self.tree

    def split(self, failing, try_on_base):
        """(new, old) of {key: what it said}. try_on_base(tree, keys) gives {key: what it says there, None if it passes}, and leaves out
        what it could not try: that stays new and nothing is kept, so the next run tries again."""
        answers = {k: self.get(k) for k in failing}
        unknown = [k for k, d in answers.items() if d is None]
        if unknown:
            with alone(self.tree):
                said_there = try_on_base(self.checkout(), unknown)
            for k, said in said_there.items():
                self.put(k, said)
                answers[k] = {"said": said}
        new, old = [], []
        for k, said in failing.items():
            before = "could not be tried on the base" if answers[k] is None else answers[k]["said"]
            (old if answers[k] and same(before, said) else new).append((k, said, before))
        return new, old


def same(a, b):
    """The same message; the runner names players and lists its failures in no fixed order. Two empty messages tell nothing."""
    def parts(text):
        return sorted(re.sub(r"^((gorge|gorge_audit|outcome|detail): )?(fail: )?", "", x) for x in text.split(" | "))
    return bool(a) and bool(b) and NO_MESSAGE not in (a, b) and parts(a) == parts(b)


# ---- go tests, dealt over processes --------------------------------------------

def seconds_table(tree):
    """{(package, test): seconds}: ours, and the engine's own list for dirac/oracle."""
    table = {}
    own = tree / ORACLE / "testdata/ci-shard-seconds.txt"
    for line in own.read_text().splitlines() if own.exists() else []:
        if line and line[0] != "#":
            table[ORACLE, line.split()[0]] = float(line.split()[1])
    for line in SECONDS.read_text().splitlines() if SECONDS.exists() else []:
        if line and line[0] != "#":
            pkg, test, sec = line.split("\t")
            table[pkg, test] = float(sec)
    return table


def test_binary(tree, pkg, trim=None):
    """The package's compiled tests, or None if it has none without extra build tags: go then writes no file.
    trim: a -run pattern; only the test files its tests need are then compiled, and all the others checked."""
    out = bins_for(tree) / (pkg.strip("./").replace("/", "-") + ".test")
    out.unlink(missing_ok=True)
    if trim and trimmed_build(tree, pkg, trim, out):
        return out
    rc, text = ec.run(["go", "test", "-c", *([] if VET else ["-vet=off"]), "-o", str(out), pkg], tree, out.with_suffix(".build.log"))
    if rc:
        raise Stop(f"the tests of {pkg} do not build:\n{text[-3000:]}")
    if trim:
        NOTES.append(f"{pkg}: the short build failed and the full one did not, see {out.with_suffix('.vet.log')} and {out.with_suffix('.short.log')}: tell whoever maintains this tool")
    return out if out.exists() else None


# what `go test` itself vets with (defaultVetFlags in cmd/go/internal/test)
TEST_VET = [f"-{x}" for x in "atomic bools buildtag directive errorsas ifaceassert nilfunc printf slog stdversion stringintconv tests".split()]


def trimmed_build(tree, pkg, pattern, out):
    """Compile the tests pattern picks, with only the files they need, while go vet type-checks and vets the package's other test files:
    a third of the full build's time for ./engine/rules, and a test file that no longer compiles still shows. True if out was built;
    False sends the caller to the full build, which then says what is wrong."""
    folder = tree / pkg
    texts = {f: f.read_text() for f in sorted(folder.glob("*_test.go"))}
    # vet reads these only against a full build of the package's tests, so they are compiled here instead
    outside = {f for f, text in texts.items() if re.search(r"^package \w+_test\b", text, re.M)}
    wanted = files_with(texts, pattern)
    if not wanted:
        return False
    need = needed_files(texts, wanted | outside)
    with tempfile.TemporaryDirectory(prefix="engine-try-") as tmp:
        def overlay(name, files):
            Path(tmp, name).write_text(json.dumps({"Replace": {str(f): "" for f in sorted(files)}}))
            return f"-overlay={tmp}/{name}"
        jobs = [(["go", "test", "-c", overlay("build", set(texts) - need), "-o", str(out), pkg], out.with_suffix(".short.log")),
                (["go", "vet", overlay("vet", outside), *TEST_VET, pkg], out.with_suffix(".vet.log"))]
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(lambda job: ec.run(job[0], tree, job[1])[0], jobs))
    if any(codes):
        out.unlink(missing_ok=True)
    return not any(codes) and out.exists()


DECLARED = re.compile(r"^(?:func (?:\([^)]*\) *)?(\w+)|(?:var|const|type) (\w+(?:, *\w+)*))", re.M)
GROUPED = re.compile(r"^(?:var|const|type) \((.*?)^\)", re.M | re.S)
RUNS_ALWAYS = re.compile(r"^func (?:init|TestMain)\(", re.M)     # these change how every test of the package runs


def declared(text):
    """Every name a Go file declares at its top level, methods too."""
    names = {n for f, v in DECLARED.findall(text) for n in (f or v).split(",")}
    for block in GROUPED.findall(text):
        names |= {n for line in re.findall(r"^\t(\w+(?:, *\w+)*)", block, re.M) for n in line.split(",")}
    return {n.strip() for n in names} - {"_", "init"}


def needed_files(texts, wanted):
    """The test files that must be compiled for the wanted ones: whatever declares a word they use, and so on, with every file that
    has an init or TestMain. A word in a comment counts too, so this can take a file too many, not leave out one it can see is used."""
    where = collections.defaultdict(set)
    for f, text in texts.items():
        for n in declared(text):
            where[n].add(f)
    need, todo = set(), [*wanted, *(f for f, text in texts.items() if RUNS_ALWAYS.search(text))]
    while todo:
        f = todo.pop()
        if f not in need:
            need.add(f)
            todo += {g for w in set(re.findall(r"\w+", texts[f])) for g in where.get(w, ())} - need
    return need


def split_outside(text, sep):
    """text cut at sep where it isn't inside brackets, as go does with a -run pattern."""
    parts, depth, inside, i = [""], 0, False, 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            parts[-1] += text[i:i + 2]
            i += 2
            continue
        if inside:                  # in [...] a round bracket is a letter like any other
            inside = c != "]"
        elif c == "[":
            inside = True
        else:
            depth += (c == "(") - (c == ")")
        if c == sep and not depth and not inside:
            parts.append("")
        else:
            parts[-1] += c
        i += 1
    return parts


def files_with(texts, pattern):
    """The files that hold a test go's -run pattern picks. Only what go and Python read alike is allowed: a test missed here would not run."""
    if not re.fullmatch(r"(?:[\w^$|().*+?/ #,:=<>'{}-]|\\[dDwWsSbB.()|*+?/$^]|\[\^?[\w ()|.*+?/-]+\])+", pattern):
        raise Stop(f"-run {pattern!r}: use a simpler pattern, or go test itself")
    tops = [split_outside(x, "/")[0] for x in split_outside(pattern.replace(" ", "_"), "|")]     # go does the same with a space
    return {f for f, text in texts.items() if any(re.search(x, t) for t in re.findall(r"^func ((?:Test|Example|Fuzz)\w*)\(", text, re.M) for x in tops)}


def hidden_name(output, texts, hidden):
    """A name the compiler missed that a left-out file holds, or None: then the error is the code's own."""
    missed = re.findall(r"undefined: (?:\w+\.)?(\w+)|missing method (\w+)|has no field or method (\w+)|undefined \(type .* has no field or method (\w+)", output)
    return next((n for m in missed for n in m if n and any(re.search(rf"\b{n}\b", texts[f]) for f in hidden)), None)


def cmd_test(gorge, a):
    flags = [x.replace("--", "-", 1) if x.startswith("--") else x for x in a.flags]
    runs = [flags[i + 1] if x == "-run" else x[5:] for i, x in enumerate(flags) if x.startswith("-run=") or x == "-run" and i + 1 < len(flags)]
    if len(runs) != 1 or not runs[0]:
        raise Stop("say once which test: -run REGEX")
    pattern = runs[0]
    if any(re.match(r"-(test\.|(bench|fuzz|c|o|n|list|skip|args|overlay|gcflags|exec|optimised)\b)", x) for x in flags):
        raise Stop("no -bench, -fuzz, -list, -skip, -n, -c, -o, -args, -overlay, -gcflags, -exec or -test.* here: use go test itself; --optimised goes before GORGE")
    folder = (gorge / a.pkg).resolve()
    if not folder.is_dir() or gorge not in folder.parents:
        raise Stop(f"{a.pkg} is not a package folder of {gorge}")
    pkg = f"./{folder.relative_to(gorge)}"
    texts = {f: f.read_text() for f in sorted(folder.glob("*_test.go"))}
    try:
        wanted = files_with(texts, pattern)
    except re.error as e:
        raise Stop(f"-run {pattern!r} is not a pattern: {e}")
    if not wanted:
        raise Stop(f"no test in {pkg} matches {pattern!r}")
    if scripts_ref(gorge) is None:
        with alone(gorge):
            card_data(gorge, bins_for(gorge) / "cards.log")
    need, t = needed_files(texts, wanted), time.time()
    hidden = sorted(set(texts) - need)
    base = ["go", "test", "-vet=off", *([] if a.optimised else [f"-gcflags={pkg}=-N -l"])]
    # the compiler is quicker when it collects less garbage; the tests themselves must run as usual
    env = dict(os.environ) if "GOGC" in os.environ else {**os.environ, "GOGC": "400"}
    env["PWD"] = str(gorge)     # in a checkout reached by a link, go would not find the hidden files under the names given
    quiet = [] if "GOGC" in os.environ else ["-exec=env -u GOGC"]
    with tempfile.TemporaryDirectory(prefix="engine-try-") as tmp:
        over = Path(tmp, "overlay.json")
        over.write_text(json.dumps({"Replace": {str(f): "" for f in hidden}}))
        rc, out = shown([*base, *quiet, f"-overlay={over}", pkg, *flags], gorge, env)
        name = hidden_name(out, texts, hidden) if rc and "[build failed]" in out else None
        if name:
            say(f"engine_try: {name} is in a test file this left out; building all of them")
            hidden = []
            rc, out = shown([*base, pkg, *flags], gorge, dict(os.environ))
    if not rc and "[no tests to run]" in out:
        say("engine_try: no test ran")
        rc = 1
    say(f"engine_try: {'FAIL' if rc else 'ok'}, {time.time() - t:.0f} s; compiled {len(texts) - len(hidden)} of {len(texts)} test files, "
        + ("optimised" if a.optimised else "not optimised (a test of speed or allocations needs --optimised before GORGE)") + ", no vet")
    return 1 if rc else 0


def cmd_kfuzz(gorge, a):
    module = re.search(r"^module (\S+)", (gorge / "go.mod").read_text(), re.M)[1]

    def note(text):     # kfuzz's own output stays as it would be by hand
        print(f"engine_try: {text}", file=sys.stderr, flush=True)

    # kfuzz names itself in its "rerun with" lines; with go-build in its path it says `go run` there, which works after this folder is gone
    with tempfile.TemporaryDirectory(prefix="engine-try-go-build-") as tmp:
        exe = a.o.absolute() if a.o else Path(tmp, "kfuzz")

        def make():
            t = time.time()
            if subprocess.run(["go", "build", "-ldflags=-s -w", *(f"-gcflags={module}/{p}=-N -l" for p in ("dirac", "dirac/kgen")), *([f"-tags={a.tags}"] if a.tags else []),
                               "-o", str(exe), "./dirac/oracle/cmd/kfuzz"], cwd=gorge, env={"GOGC": "400", **os.environ}).returncode:
                raise Stop("kfuzz does not build (errors above)")
            note(f"kfuzz built in {time.time() - t:.0f} s, not optimised{f': {exe}' if a.o else ''}")

        make()
        if not a.flags:
            return 0
        rc, err = shown([str(exe), *a.flags], gorge, dict(os.environ), only_errors=True)
        old = re.search(r"run `?make (dirac-tables|compile-cards|fetch-cards)", err) if rc else None
        if old:
            note("the card data is older than the engine; bringing it up to date")
            with alone(gorge):
                # only dirac's tables: 40 s less than starting from the card scripts
                if old[1] != "dirac-tables" or ec.run(["make", "dirac-tables"], gorge, bins_for(gorge) / "cards.log")[0]:
                    card_data(gorge, bins_for(gorge) / "cards.log")
            make()      # the program holds the list of ids, which kgen may just have rewritten
            rc, _ = shown([str(exe), *a.flags], gorge, dict(os.environ), only_errors=True)
    return rc if rc >= 0 else 128 - rc


def shown(cmd, cwd, env, only_errors=False):
    """Run it, passing its output on as it comes; (exit code, output). only_errors: its output stays apart, and only its errors are returned.
    If this program is told to stop, so is the one it runs."""
    out, to = [], sys.stderr if only_errors else sys.stdout
    streams = {"stderr": subprocess.PIPE} if only_errors else {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}
    before = signal.signal(signal.SIGTERM, lambda *_: sys.exit(128 + signal.SIGTERM))
    try:
        with subprocess.Popen(cmd, cwd=cwd, env=env, text=True, errors="replace", **streams) as p:
            try:
                for line in p.stderr if only_errors else p.stdout:
                    print(line, end="", file=to, flush=True)
                    out.append(line)
            except BaseException:
                p.terminate()
                raise
        return p.returncode, "".join(out)
    finally:
        signal.signal(signal.SIGTERM, before)


def deal(tests, weight, n):
    """tests in n lists, heaviest first, each to the list with the least so far."""
    lists, load = [[] for _ in range(n)], [0.0] * n
    for t in sorted(tests, key=lambda t: (-weight(t), t)):
        i = load.index(min(load))
        lists[i].append(t)
        load[i] += weight(t)
    return [x for x in lists if x]


def read_tests(out):
    """{test: (PASS, FAIL or SKIP, what it said)}. As engine_check.test_blocks, but a line the test prints doesn't end its message."""
    said, result, current = {}, {}, None
    for line in out.splitlines():
        start = re.match(r"=== (?:RUN|CONT|NAME)\s+(\S+)", line)
        end = re.match(r"\s*--- (FAIL|PASS|SKIP): (\S+)", line)
        if start:
            current = start[1]
        elif end:
            current = end[2]
            result[current] = end[1]
        elif current and line.startswith(" "):
            said.setdefault(current, []).append(re.sub(r"/(tmp|home)/\S+/|\(?\b\d+(\.\d+)?s\b\)?", "", line.strip()))
    return {n: (r, "\n".join(said.get(n, []))) for n, r in result.items()}


def run_tests(tree, pkg, tests=None, regex=".", procs=PROCS, timeout=1800, trim=False):
    """Run a package's tests in several processes. tests: names (Test or Test/sub), or None for those regex matches.
    Returns (number run, {failing test: what it said}, [what did not run or finish], {test: seconds})."""
    n, results, broken, took = play_tests(tree, pkg, tests, regex, procs, timeout, trim)
    failed = {t: said for t, (r, said) in results.items() if r == "FAIL"}
    # a parent that only reports its failing subtests says nothing of its own
    return n, {t: said for t, said in failed.items() if said or not any(o.startswith(t + "/") for o in failed)}, broken, took


def play_tests(tree, pkg, tests, regex, procs=PROCS, timeout=1800, trim=False):
    """As run_tests, with {test: (result, what it said)} for every test."""
    exe, log = test_binary(tree, pkg, regex if trim else None), bins_for(tree)
    env = {**os.environ, "GORGE_CARDS": str(tree / ".cards")}
    built, broken = [], []
    if exe:
        r = subprocess.run([exe, "-test.list", regex], cwd=tree / pkg, capture_output=True, text=True, env=env, timeout=timeout)
        if r.returncode:
            return 0, {}, [f"{pkg}: its tests can't even be listed (exit {r.returncode}): {(r.stdout + r.stderr)[-600:]}"], {}
        built = [x for x in r.stdout.splitlines() if x.startswith(("Test", "Example", "Fuzz"))]  # what a plain go test runs
    if tests is None:
        if not built:
            return 0, {}, [f"{pkg}: no test matches {regex!r} (whole top-level names, no /)"], {}
        if pkg == ORACLE and len(built) > WHOLE and os.environ.get("DIRAC_ORACLE_WHOLE") != "1":
            raise Stop(f"{regex!r} picks {len(built)} tests of {pkg}, hours of games: name fewer")
        tests = built
    else:
        bodies = test_bodies(tree / pkg)
        absent = [t for t in tests if t.split("/")[0] not in built]
        tagged = [t for t in absent if t in bodies and re.search(r"^//go:build ", (tree / pkg / bodies[t][0]).read_text(errors="replace"), re.M)]
        if tagged:
            NOTES.append(f"{pkg}: built only with extra tags, so not run: {listing(tagged)}")
        lost = sorted(set(absent) - set(tagged))
        if lost:
            broken.append(f"{pkg}: no such test in the built package: {listing(lost)}")
        tests = [t for t in tests if t not in absent]
    if not tests:
        return 0, {}, broken, {}
    table = seconds_table(tree)
    lists = deal(tests, lambda t: table.get((pkg, t), 0.1), procs)

    def one(i):
        # -run takes A/x|B/y; whole names only
        rx = "|".join("/".join(f"^{re.escape(p)}$" for p in t.split("/")) for t in lists[i])
        return ec.run([str(exe), "-test.v", f"-test.timeout={timeout}s", "-test.run", rx], tree / pkg, log / f"{exe.stem}.{i}.log", env=env, timeout=timeout + 60)
    with concurrent.futures.ThreadPoolExecutor(len(lists)) as pool:
        runs = list(pool.map(one, range(len(lists))))
    results, took = {}, {}
    for i, (rc, out) in enumerate(runs):
        got = read_tests(out)
        results |= got
        for n, s in re.findall(r"^--- \w+: (\S+) \(([\d.]+)s\)", out, re.M):
            took[n] = float(s)
        crashed = re.search(r"^(panic:|fatal error:|signal: |exit status )|test timed out|engine_check: timed out", out, re.M)
        if rc and (crashed or not any(r == "FAIL" for r, _ in got.values())):
            broken.append(f"{pkg}: a process crashed or timed out, see {log / f'{exe.stem}.{i}.log'}")
    missing = [t for t in tests if t not in results]
    if missing:
        broken.append(f"{pkg}: did not run: {listing(missing)}")
    skipped = [t for t in tests if results.get(t, ("",))[0] == "SKIP"]
    if skipped:
        NOTES.append(f"{pkg}: skipped themselves: {listing(skipped)}")
    return len(tests) - len(missing), results, broken, took


def listing(names, most=8):
    names = sorted(names)
    return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")


# ---- choosing -------------------------------------------------------------------

def changed_files(gorge, commit):
    names = (ec.git(gorge, "diff", "--name-only", "--no-renames", commit) or "").splitlines()
    return sorted({*names, *(ec.git(gorge, "ls-files", "--others", "--exclude-standard") or "").splitlines()})


def card_names(gorge):
    """Every card's name, by the first line of its script."""
    names = set()
    for p in (gorge / ".cards/cardsfolder").rglob("*.txt"):
        with open(p, errors="replace") as f:
            first = f.readline()
        if first.startswith("Name:"):
            names.add(first[5:].strip())
    return names


def tests_to_run(gorge, files):
    """{package: test names} from the changed test files and the one beside each changed Go file."""
    out = {}
    for name in files:
        if not name.endswith(".go"):
            continue
        path = gorge / (name if name.endswith("_test.go") else name[:-3] + "_test.go")
        if path.is_file():
            found = re.findall(r"(?m)^func (Test\w*)\(\w+ \*testing\.T\)", path.read_text(errors="replace"))
            if found:
                out.setdefault("./" + str(path.parent.relative_to(gorge)), set()).update(found)
    return out


def added_text(gorge, commit, files):
    text = [ln[1:] for ln in (ec.git(gorge, "diff", "-U0", commit) or "").splitlines() if ln.startswith("+")]
    for name in (ec.git(gorge, "ls-files", "--others", "--exclude-standard") or "").splitlines():
        if name.endswith((".go", ".json", ".tsv", ".txt")) and (gorge / name).is_file():
            text.append((gorge / name).read_text(errors="replace"))
    return "\n".join(text)


def touched_cards(text, known, asked=()):
    """The known card names that appear in the added text, and those asked for. A name of one word ("Reason", "Fear") counts only in quotes."""
    found = set(asked) | ({m.split(":", 1)[-1] for m in re.findall(r'"((?:p\d:)?\w+)"', text)} & known)
    known = {n for n in known if n in text and re.search(r"\W", n)}  # a pattern of every card's name is slow
    if known:
        pattern = r"(?<![\w-])(?:" + "|".join(re.escape(n) for n in sorted(known, key=len, reverse=True)) + r")(?![\w-])"
        found |= set(re.findall(pattern, text))
    return found


def standing_tests(gorge, path=ALWAYS):
    """({package: tests}, [those this engine doesn't have]) of the standing list."""
    out, gone = collections.defaultdict(set), []
    for line in path.read_text().splitlines():
        parts = line.split("#")[0].split()
        if not parts:
            continue
        if len(parts) != 2:
            raise Stop(f"{path.name}: want '<package> <test>  # the fault', got: {line}")
        pkg, test = parts
        if (gorge / pkg).is_dir() and test in test_bodies(gorge / pkg):
            out[pkg].add(test)
        else:
            gone.append(f"{pkg} {test}")
    return out, gone


def untested(gorge, files):
    """Changed Go files that no test is picked for."""
    return [f for f in files if f.endswith(".go") and not f.endswith("_test.go") and not (gorge / (f[:-3] + "_test.go")).is_file()]


def card_scenarios(cards, into, top=ROOT):
    """Copies our imported scenario files of the touched cards under into; returns how many. The engine's own suite runs whole."""
    n = 0
    for label, folder in ((d.replace("/", "-"), top / d) for d in SCENARIOS):
        for path in sorted(folder.rglob("*.json")) if folder.is_dir() else []:
            try:
                doc = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(doc, dict) and doc.get("card") in cards and doc.get("scenarios"):
                copy = into / label / path.relative_to(folder)    # folders hold files of the same name
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_text(path.read_text())
                n += 1
    return n


def scenario_failures(rows):
    """One line a scenario that gorge failed or dirac did not play the same way."""
    out = []
    for case, r in sorted(rows.items()):
        fails = (r.get("gorge_orig_fails") or []) + (r.get("gorge_fails") or [])
        if r["verdict"] != "agree" or fails:
            out.append(f"{case}: {r['verdict']} | {' | '.join(dict.fromkeys(fails)) or r.get('detail', '')}")
    return out


def test_bodies(folder):
    """{test: (file, its source)} of a package."""
    out = {}
    for f in sorted(folder.glob("*_test.go")):
        s = f.read_text(errors="replace")
        ms = list(re.finditer(r"^func (Test\w+)\(", s, re.M))
        for m, n in zip(ms, [*ms[1:], None]):
            out[m[1]] = (f.name, s[m.start():n.start() if n else len(s)])
    return out


def recordings(gorge):
    """[(file name without ending, the cards in its decks, the tests that replay it)] for the recorded games."""
    bodies = test_bodies(gorge / ORACLE)
    shards = sorted(t for t in bodies if re.fullmatch(r"TestReproManifest\d+", t))
    names, by_file, globs = collections.defaultdict(set), collections.defaultdict(set), {}
    for t, (f, body) in bodies.items():
        by_file[f].add(t)
        for w in set(re.findall(r"[A-Za-z0-9_\-]+", body)):
            names[w].add(t)
        m = re.search(r'stdReprosGlob\w*\(t, ((?:"[^"]+"(?:,\s*)?)+)', body)
        for pool in re.findall(r'"([^"]+)"', m[1]) if m else ():
            globs.setdefault(pool, t)
    # recordings listed in a table outside any test: the file's tests read them
    tables = collections.defaultdict(set)
    for f, tests in by_file.items():
        for w in set(re.findall(r"[A-Za-z0-9_\-]+", (gorge / ORACLE / f).read_text(errors="replace"))):
            tables[w] |= tests
    out = []
    data = gorge / ORACLE / "testdata"
    for p in sorted([*data.glob("*.repro.json"), *data.glob("repro/*.repro.json")]):
        d, base = json.loads(p.read_text()), p.name[:-len(".repro.json")]
        cards = {c for deck in d.get("cards", []) + d.get("more_cards", []) for c in deck}
        if d.get("named") and shards:
            tests = {f"TestReproManifest{zlib.crc32(base.encode()) % len(shards)}/{base}"}  # reproManifestShardOf
        elif d.get("pool") in globs and p.parent.name == "repro":
            tests = {f"{globs[d['pool']]}/{base}"}
        else:
            tests = names.get(base) or tables.get(base) or set()
        out.append((base, cards, tests))
    return out


def real_decks(cards):
    """{set: [(deck, [[count, name], ...])]} from the real draft decks: those that hold one of the cards, or any if there are none."""
    out = {}
    for s in ("mh3", "fdn"):
        with gzip.open(ec.REAL_LISTS[s], "rt") as f:
            head, *lines = f.read().splitlines()
        lines = [line for line in lines if any(c in line for c in cards)] if cards else lines[:5000]
        rows = [(r["deck"], [e.split(" ", 1) for e in r["cards"].split("|")]) for r in csv.DictReader([head, *lines], delimiter="\t")]
        out[s] = [d for d in rows if not cards or cards & {n for _, n in d[1]}]
    return out


def pick_recordings(gorge, recs, cards):
    """The recorded games to replay for these cards: named after one first, then by how rare the card is, within REPLAY_BUDGET."""
    slugs = [re.sub(r"[^a-z0-9]+", "_", c.lower().replace("'", "")).strip("_") for c in cards]
    count = collections.Counter(c for _, held, _ in recs for c in held)
    hits = [(not any(s in base for s in slugs), min(count[c] for c in held & cards), base, tests) for base, held, tests in recs if held & cards]
    table, budget, chosen, left, bare = seconds_table(gorge), REPLAY_BUDGET, set(), 0, 0
    for _, _, base, tests in sorted(hits, key=lambda h: h[:3]):
        if not tests:
            bare += 1
            continue
        new = tests - chosen
        cost = max((table.get((ORACLE, t.split("/")[0]), 0.5) if "/" not in t else 0.5) for t in tests) if new else 0
        if cost > budget:
            left += 1
            continue
        budget -= cost
        chosen |= new
    return chosen, len(hits) - left - bare, left, bare


# ---- random games ---------------------------------------------------------------

def random_games(tree, bins, known, cards, seed, work, rows):
    """Games dirac against gorge at every decision: real decks that hold the cards, and MH3's synthetic pool."""
    runs = []
    for s, decks in rows.items():
        if len(decks) < 2:
            continue
        pick = random.Random(f"{seed}-{s}").sample(decks, min(len(decks) // 2 * 2, 2 * GAMES))
        folder = work / s
        folder.mkdir()
        for name, deck in pick:
            (folder / f"{name}.json").write_text(json.dumps({"name": name, "cards": [{"name": n, "count": int(c)} for c, n in deck]}))
        (work / f"{s}.tsv").write_text("".join(f"{a[0]}\t{b[0]}\n" for a, b in zip(pick[::2], pick[1::2])))
        kernel = ["-kernel", "fdn", "-set", "fdnblbmh3", "-decks", str(folder)]
        runs += [(f"{s} decks, {x}", kernel, ["-pairs-file", str(work / f"{s}.tsv"), "-pairs", str(len(pick) // 2), "-surface", x]) for x in ec.SURFACES]
    runs += [(f"std-mh3, {x}", ["-synth", "std-mh3"], ["-pairs", str(GAMES), "-surface", x]) for x in ec.SURFACES]
    failing, repros, broken, games = {}, {}, [], 0
    for label, kernel, args in runs:
        out_dir = work / re.sub(r"\W+", "-", label)
        cmd = [str(bins / "kfuzz"), *kernel, *args, "-seed", str(seed), "-mulligans", "1", "-absolute", "-keep-going", "-shrink", "0",
               "-workers", str(PROCS), "-out", str(out_dir)]
        rc, out = ec.run(cmd, tree, out_dir.with_suffix(".log"))
        s = ec.kfuzz_summary(out)
        if s is None or not s["games"]:
            broken.append(f"{label}: no games played: {out[-300:]}")
            continue
        games += s["games"]
        extra = ec.verdict_extras(rc, out)
        if s["hang"] or s["error"] or extra:
            broken.append(f"{label}: {s['hang']} hung, {s['error']} errored {extra or ''}  [{' '.join(cmd)}]")
        pairs = int(args[args.index("-pairs") + 1])
        idle = pairs - s["games"] + ec.capacity(out)
        if idle > max(5, pairs // 5):
            broken.append(f"{label}: only {pairs - idle} of {pairs} games were played to an end (the rest: refused cards or pairs, or out of room)  [{' '.join(cmd)}]")
        found = [p for p in out_dir.glob("*.repro.json") if re.match(r"(divergent|unmodelled)-", p.name)] if out_dir.is_dir() else []
        if len(found) < s["divergent"] + s["unmodelled"]:
            broken.append(f"{label}: {s['divergent'] + s['unmodelled']} bad games, {len(found)} recorded")
        for p in found:
            # the key holds the dealt cards too: another choice of cards deals other games under the same number
            key = f"game {label}, seed {seed}, {p.name}, {hashlib.sha1(json.dumps(json.loads(p.read_text())['cards']).encode()).hexdigest()[:8]}"
            repros[key] = (p, kernel)
            wrong, trouble = replay(tree, bins, p, kernel)
            if wrong:
                failing[key] = wrong
            else:  # never "as on the base"
                broken.append(f"{key}: went wrong in the run, but its replay is {trouble or 'clean, so it is not repeatable'}")

    def on_base(base, keys):
        base_bins = build(base)
        there = {k: replay(base, base_bins, *repros[k]) for k in keys}
        return {k: wrong for k, (wrong, trouble) in there.items() if not trouble}
    new, old = known.split(failing, on_base)
    return games, [(f"{k}  [kfuzz {' '.join(repros[k][1])} -repro {repros[k][0]}]", s, b) for k, s, b in new], old, broken


# ---- commands -------------------------------------------------------------------

def cmd_boards(gorge, a):
    t = time.time()
    res = play_boards(gorge, build(gorge), a.files)
    bad = [(n, w) for n, w in res if w]
    for n, w in bad:
        say(f"FAIL {n}: {w[:1500]}")
    say(f"engine_try: {len(res) - len(bad)} of {len(res)} boards as they should be ({time.time() - t:.0f} s)")
    return 1 if bad else 0


def timed_tests(*args, **kw):
    t = time.time()
    return run_tests(*args, **kw), time.time() - t


class Report:
    def __init__(self):
        self.new, self.old, self.not_run = [], [], []

    def tests(self, tree, known, pkg, tests=None, regex=".", ran=None):
        """ran: what timed_tests gave, if they ran already."""
        (n, failed, broken, took), seconds = ran or timed_tests(tree, pkg, tests, regex)
        notes = len(NOTES)

        def on_base(base, keys):
            names = [k.split(" ", 1)[1] for k in keys]
            exists = set(test_bodies(base / pkg)) if (base / pkg).is_dir() else set()
            here = [x for x in names if x.split("/")[0] in exists]
            results = play_tests(base, pkg, here, ".")[1] if here else {}
            there = {x: None for x in names if x not in here}  # no such test there: the failure is the change's
            for x in here:
                result, said = results.get(x, ("", ""))
                if result in ("PASS", "FAIL"):
                    there[x] = (said or NO_MESSAGE) if result == "FAIL" else None
                elif x.split("/")[0] in results and "/" in x:
                    there[x] = None  # its parent ran without such a subtest
            return {f"{pkg} {x}": said for x, said in there.items()}
        new, old = known.split({f"{pkg} {k}": v or NO_MESSAGE for k, v in failed.items()}, on_base)
        self.new += new
        self.old += old
        del NOTES[notes:]  # what the base skipped is no news
        if old:
            there, here = test_bodies(known.tree / pkg), test_bodies(tree / pkg)
            edited = {k.split(" ", 1)[1] for k, *_ in old if there and (top := k.split(" ", 1)[1].split("/")[0]) in here and here[top][1] != there.get(top, "  ")[1]}
            if edited:
                NOTES.append(f"{pkg}: the change edits these tests, and they fail as on the base: {listing(edited)}")
        self.not_run += broken
        say(f"  {pkg}: {n} tests, {len(new)} new failures, {len(old)} known ({seconds:.0f} s)")
        return took


def digest(*texts):
    return hashlib.sha1("\0".join(texts).encode()).hexdigest()[:8]


def suite_failures(rows, before, own):
    """The engine's own scenarios, beside the outcomes its base commit recorded: (failures among own, the others). rows: scenbridge's;
    before: {case: outcome}; own: the cases the change adds or edits. Another case that never passed and still says the same is old."""
    mine, other = {}, {}
    for r in rows:
        case, now = r["case"], r["outcome"]
        if now != "pass" and (case in own or now != before.get(case)):
            (mine if case in own else other)[f"rules scenario {case}"] = f"{before.get(case, 'not there')} -> {now} | {r['gorge']} | {r['gorge_audit']} | {r['detail']}"
    return mine, other


def check_suite(gorge, known, rep, commit, files):
    def play(tree, tmp):
        out = new_folder(tmp) / "suite.tsv"
        r = subprocess.run([bins_for(tree) / "scenbridge", "-suite", "-out", out], cwd=tree, capture_output=True, text=True)
        if not out.exists():
            raise Stop("the engine's scenarios did not run:\n" + r.stderr[-1500:])
        with open(out) as f:
            return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
    text = ec.git(gorge, "show", f"{commit}:./dirac/oracle/testdata/scenbridge/suite.baseline.tsv") or ""
    before = dict(x.split("\t")[:2] for x in text.splitlines() if x and not x.startswith("#"))
    edited = {f"suite/{f[len(SUITE) + 1:]}#{n}" for f in files if f.startswith(SUITE + "/") and f.endswith(".json") and (gorge / f).exists()
              for n in changed_boards((gorge / f).read_text(), ec.git(gorge, "show", f"{commit}:./{f}"))}
    with tempfile.TemporaryDirectory() as tmp:
        rows = play(gorge, Path(tmp, "head"))
        own, other = suite_failures(rows, before, edited)

        def on_base(base, keys):
            build(base)
            there = suite_failures(play(base, Path(tmp, "base")), before, set())[1]
            return {k: there.get(k) for k in keys}
        new, old = known.split(other, on_base)
    rep.new += [(k, v, None) for k, v in own.items()] + new
    rep.old += old
    say(f"  the engine's own scenarios: {len(rows)}, {len(own) + len(new)} new failures, {len(old)} known")


def our_new_boards(d):
    """{(folder, "file#board")} of the boards in d that are not on top/main yet."""
    fork = ec.git(ROOT, "merge-base", "origin/top/main", "HEAD") or "HEAD"
    here = d.relative_to(ROOT).as_posix()
    names = {*(ec.git(ROOT, "diff", "--name-only", fork, "--", here) or "").splitlines(),
             *(ec.git(ROOT, "ls-files", "--others", "--exclude-standard", "--", here) or "").splitlines()}
    return {(Path(f).parent.name, f"{Path(f).name}#{n}") for f in names if f.endswith(".json") and (ROOT / f).exists()
            for n in changed_boards((ROOT / f).read_text(), ec.git(ROOT, "show", f"{fork}:{f}"))}


def is_own(folder, name, mine):
    """An offer's name goes on after the board's: what it said."""
    return any(folder == f and (name == n or name.startswith(n + " ")) for f, n in mine)


def check_folder(known, rep, gorge, bins, d):
    """One folder of our tests (tools/mh3text/check.py), its lists of known failures and then the base commit taken off. A board that is
    not on top/main yet must simply pass."""
    mine = our_new_boards(d)
    listed = {("failed", *k) for k in boardcheck.listed(d / "known-failures.txt")} | {("dirac can't play", *k) for k in boardcheck.listed(d / "gorge-only.txt", "scenario")}

    def look(tree, programs):
        summary, failed, unplayed, _ = boardcheck.outcomes(tree, d, programs)
        got = {("failed", *k): v for k, v in failed.items()} | {("dirac can't play", *k): v for k, v in unplayed.items()}
        if (d / "refused").is_dir():
            got |= {("failed", "refused", n): w for n, w in play_boards(tree, programs, [d / "refused"]) if w}
        return summary, got

    def folder(k):
        return {"scenario": "scenarios", "offer": "offers"}.get(k[1], k[1])

    def key(k):
        return f"{d.name}: {k[0]}: {k[1]} {k[2]} ({digest((d / folder(k) / k[2].split('#')[0]).read_text())})"
    summary, got = look(gorge, bins)

    def on_base(base, keys):
        there = {key(k): v for k, v in look(base, build(base))[1].items()}
        return {k: there.get(k) for k in keys}
    left = {k: v for k, v in got.items() if k not in listed}
    own = {k: v for k, v in left.items() if k[0] == "failed" and is_own(folder(k), k[2], mine)}
    new, old = known.split({key(k): v for k, v in left.items() if k not in own}, on_base)
    new += [(key(k), v, None) for k, v in own.items()]
    rep.new += new
    rep.old += old
    say(f"  {d.name}: {summary}; {len(new)} new failures, {len(old)} known on the base, {len(got.keys() & listed)} on its list")


def check_cards(gorge, known, rep, cards):
    """The reviewed claims and the imported scenarios of the touched cards."""
    claims = [c for c in card_behaviour.load_claims() if c["card"] in cards]
    mark = digest(json.dumps(claims, sort_keys=True))

    def judge(tree, work):
        bad = card_behaviour.weakened(claims, tree)
        new, _, _ = card_behaviour.judge(claims, bad, card_behaviour.observe(tree, claims, work / "claims"), None)
        # a claim with an open issue may fail; engine_check.py holds it to the base
        return {f"claim {n} ({mark})": n for n in new if "no base to show it is not new" not in n}

    def play(tree, work):
        if not card_scenarios(cards, work / "scenarios"):
            return {}
        files = digest(*(p.read_text() for p in sorted((work / "scenarios").rglob("*.json"))))
        rows = card_behaviour.bridge(tree, bins_for(tree) / "scenbridge", work / "scenarios", work / "bridge")
        return {f"scenario {x.split(': ', 1)[0]} ({files})": x for x in scenario_failures(rows)}
    for label, look in (("card claims", judge if claims else None), ("imported scenarios", play if cards else None)):
        if look is None:
            continue
        with tempfile.TemporaryDirectory() as tmp:
            def on_base(base, keys, look=look, tmp=tmp):
                build(base)
                there = look(base, new_folder(tmp, "base"))
                # a check that broke here is never "as before"
                return {k: there.get(k) for k in keys if "runner error" not in k and "runner error" not in (there.get(k) or "")}
            try:
                new, old = known.split(look(gorge, new_folder(tmp, "head")), on_base)
            except card_behaviour.RunnerError as e:
                rep.not_run.append(f"{label}: {e}")
                continue
            rep.new += new
            rep.old += old
            say(f"  {label} of the touched cards: {len(new)} new failures, {len(old)} known")


def new_folder(*parts):
    d = Path(*parts)
    d.mkdir()
    return d


def cmd_change(gorge, a):
    global VET
    start, VET = time.time(), a.handoff
    commit = ec.base_commit(gorge, a.base)
    if not commit:
        raise Stop("no base commit: fetch top/main (or gorge/claude/arena-next for an old engine branch), or pass --base")
    files, state = changed_files(gorge, commit), state_of(gorge)
    if not (files or a.card or a.boards or a.tests or a.handoff):
        raise Stop(f"nothing differs from the base {commit[:10]}: name --card, --boards or --base")
    if not (gorge / ".cards/cardsfolder").is_dir():
        card_data(gorge, CACHE / "cards.log")
    recs, names = recordings(gorge), card_names(gorge)
    if not names:
        raise Stop("the card data holds no card names")
    cards = touched_cards(added_text(gorge, commit, files), names, a.card) - BASICS
    if set(a.card) - names:
        raise Stop(f"no card script names {', '.join(sorted(set(a.card) - names))}: check the spelling")
    rows = real_decks(cards)
    replays, n_rec, left, bare = pick_recordings(gorge, recs, cards)
    tests = tests_to_run(gorge, files)
    say(f"base {commit[:10]}, {len(files)} changed files; cards: {', '.join(sorted(cards)) or 'none named (add --card NAME)'}")
    bare_files = untested(gorge, files)
    if bare_files:
        say(f"no test file beside, so only the boards and games reach them: {', '.join(bare_files[:12])}{f' and {len(bare_files) - 12} more' if len(bare_files) > 12 else ''}")
    say(f"tests in and beside the changed files: {', '.join(f'{len(v)} in {k}' for k, v in tests.items()) or 'none'}")
    say(f"recorded games holding them: {n_rec} to replay; {left} left for the merge (over {REPLAY_BUDGET} s), {bare} that no test replays")
    standing, gone = standing_tests(gorge)
    for pkg, names_ in standing.items():
        tests.setdefault(pkg, set()).update(names_)
    say(f"standing tests ({ALWAYS.name}): {sum(map(len, standing.values()))}{'; not in this engine: ' + ', '.join(gone) if gone else ''}")
    if a.plan:
        for t in sorted(replays):
            say(f"  {t}")
        return 0
    known, rep = Known(gorge, commit), Report()
    bins = build(gorge)
    t = time.time()
    folders = [d for d in sorted((ROOT / "tools/mh3text").iterdir()) if (d / "known-failures.txt").exists()]
    check_suite(gorge, known, rep, commit, files)
    rep.new += [(f"dirac now refuses {c}", "it did not on the base", None) for c in sorted(ec.refused_names(gorge) - ec.refused_names(gorge, commit) - set(a.allow_refused))]
    for d in folders:
        try:
            check_folder(known, rep, gorge, bins, d)
        except boardcheck.Broken as e:
            rep.not_run.append(f"boards in {d}: {e}")
    if a.boards:
        rep.new += [(f"board {n}", w, None) for n, w in play_boards(gorge, bins, a.boards) if w]
    check_cards(gorge, known, rep, cards)
    say(f"  boards: done ({time.time() - t:.0f} s)")
    with tempfile.TemporaryDirectory(prefix="engine-try-") as tmp:
        t, work = time.time(), Path(tmp)
        games, new, old, broken = random_games(gorge, bins, known, cards, a.seed or int(commit[:7], 16), work, rows)
        rep.new += new
        rep.old += old
        rep.not_run += broken
        say(f"  random games: {games}, {len(new)} new failures, {len(old)} known ({time.time() - t:.0f} s)")
        if new:
            keep = Path(tempfile.mkdtemp(prefix="engine-try-games-"))
            shutil.copytree(work, keep, dirs_exist_ok=True)
            rep.new = [(k.replace(str(work), str(keep)), s, b) for k, s, b in rep.new]
    for rx in a.tests:
        pkg, _, pattern = rx.rpartition(":")
        rep.tests(gorge, known, pkg or ORACLE, regex=pattern)
    if replays:
        tests.setdefault(ORACLE, set()).update(replays)
    if a.handoff:
        tests.pop("./dirac", None)
        rep.tests(gorge, known, "./dirac")
        # Side by side: one pinned game of TestSetHeads takes most of a minute on one core. When tests of engine/rules run below,
        # that needs its full build anyway; a changed test file there gets it too, because its variables are only set up in a full build.
        trim = "./engine/rules" not in tests and not any(re.fullmatch(r"engine/rules/[^/]*_test\.go", f) for f in files)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            jobs = {"./engine/rules": pool.submit(timed_tests, gorge, "./engine/rules", regex=STATIC, trim=trim),
                    "./internal/archtest": pool.submit(timed_tests, gorge, "./internal/archtest")}
        for pkg, job in jobs.items():
            rep.tests(gorge, known, pkg, regex=STATIC if pkg == "./engine/rules" else ".", ran=job.result())
    for pkg, names in sorted(tests.items()):
        rep.tests(gorge, known, pkg, sorted(names))
    say("")
    for title, rows_ in (("KNOWN, the same on the base", rep.old), ("NEW", rep.new)):
        if rows_:
            say(f"{title}:")
        for k, said, before in rows_:
            say(f"  {k}")
            if title == "NEW":
                say("    " + "\n    ".join((said or "").splitlines()[:12]))
                if before:
                    say("    (it fails on the base too, but says something else there)")
    if state_of(gorge) != state:
        rep.not_run.append("GORGE was edited during the run, so its parts tested different code: run it again")
    for x in NOTES:
        say(f"note: {x}")
    for x in rep.not_run:
        say(f"DID NOT RUN: {x}")
    bad = len(rep.new) + len(rep.not_run)
    say(f"engine_try: {'FAIL' if bad else 'PASS'}: {len(rep.new)} new, {len(rep.old)} known, {len(rep.not_run)} did not run; {state[0][:10]}{' with uncommitted changes' if state[2] else ''} against {commit[:10]}; {(time.time() - start) / 60:.1f} min")
    return 1 if bad else 0


def cmd_measure(gorge, a):
    """Refresh tools/engine_try_seconds.tsv, by which tests are dealt over the processes."""
    table = {k: v for k, v in seconds_table(gorge).items() if k[0] != ORACLE}
    ec.run([sys.executable, str(ROOT / "tools/engine_cards.py"), str(gorge)], ROOT, CACHE / "cards.log")
    for pkg in a.packages:
        t = time.time()
        n, failed, broken, took = run_tests(gorge, pkg)
        say(f"{pkg}: {n} tests in {time.time() - t:.0f} s, {sum(took.values()):.0f} s added up; failed: {', '.join(sorted(failed)) or 'none'} {broken or ''}")
        table = {k: v for k, v in table.items() if k[0] != pkg} | {(pkg, k): v for k, v in took.items() if v >= 0.3}
    head = "# <package> <test> <seconds>: tests of 0.3 s and more, with one process a core. Written by tools/engine_try.py measure.\n"
    SECONDS.write_text(head + "".join(f"{p}\t{k}\t{v:.1f}\n" for (p, k), v in sorted(table.items())))
    return 0


def cmd_known(gorge, a):
    commit = ec.base_commit(gorge, a.base)
    if not commit:
        raise Stop("no base commit: pass --base")
    k = Known(gorge, commit)
    if a.forget:
        gone = [d for d in k.all() if re.search(a.forget, d["key"])]
        for d in gone:
            k.path(d["key"]).unlink(missing_ok=True)
        say(f"forgot {len(gone)}: {listing(d['key'] for d in gone)}")
        return 0
    for d in k.all():
        say(f"{'fails ' if d['said'] else 'passes'} {d['key']}  ({d['tried']})")
    say(f"base {commit[:10]}: {k.dir}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("boards")
    b.add_argument("gorge", type=Path)
    b.add_argument("files", nargs="+")
    o = sub.add_parser("test")
    o.add_argument("--optimised", action="store_true", help="compile as usual, 5 s more: for tests of speed or allocations, or long loops")
    o.add_argument("gorge", type=Path)
    o.add_argument("pkg", help="the package's folder, such as ./dirac")
    o.add_argument("flags", nargs=argparse.REMAINDER, help="-run REGEX and any other go test flags")
    f = sub.add_parser("kfuzz")
    f.add_argument("-o", type=Path, metavar="FILE", help="keep the program here")
    f.add_argument("--tags", help="go build tags; netseats makes the build several times longer")
    f.add_argument("gorge", type=Path)
    f.add_argument("flags", nargs=argparse.REMAINDER, help="kfuzz's own flags; files in them are looked up from GORGE")
    c = sub.add_parser("change")
    c.add_argument("gorge", type=Path)
    c.add_argument("--card", action="append", default=[], metavar="NAME")
    c.add_argument("--boards", action="append", default=[], metavar="PATH", help="your own board files")
    c.add_argument("--tests", action="append", default=[], metavar="[PKG:]REGEX", help="more go tests; PKG defaults to ./dirac/oracle")
    c.add_argument("--allow-refused", action="append", default=[], metavar="NAME", help="a card this change means to refuse")
    c.add_argument("--handoff", action="store_true")
    c.add_argument("--base")
    c.add_argument("--seed", type=int, help="random games on another deal (default: one deal per base commit)")
    c.add_argument("--plan", action="store_true")
    k = sub.add_parser("known")
    k.add_argument("gorge", type=Path)
    k.add_argument("--base")
    k.add_argument("--forget", metavar="REGEX", help="drop these answers, so that they are tried again")
    m = sub.add_parser("measure", help="refresh the test times the dealing uses (for whoever maintains this tool)")
    m.add_argument("gorge", type=Path)
    m.add_argument("packages", nargs="+")
    a = p.parse_args(argv)
    gorge = a.gorge.resolve()
    try:
        if not (gorge / "dirac").is_dir():
            raise Stop(f"{gorge} has no dirac/")
        CACHE.mkdir(parents=True, exist_ok=True)
        os.environ.pop("GORGE_CARDS", None)  # each checkout is tested with its own card data
        run = {"boards": cmd_boards, "test": cmd_test, "kfuzz": cmd_kfuzz, "change": cmd_change, "known": cmd_known, "measure": cmd_measure}[a.cmd]
        with alone(gorge) if a.cmd not in ("known", "test", "kfuzz") else contextlib.nullcontext():
            return run(gorge, a)
    except (Stop, ec.CheckError, boardcheck.Broken, OSError, subprocess.SubprocessError) as e:
        print(f"engine_try: could not run: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
