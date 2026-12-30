#!/usr/bin/env python3
"""Check a dirac engine checkout before it is merged. MH3 is always in it.

    python3 tools/engine_check.py PATH_TO_GORGE [--base REF] [--seed N] [--all]

PATH_TO_GORGE is the engine's folder: gorge-organic in a checkout of top/main, or a checkout of an old gorge/ branch.

Default (about 10 minutes on 4 cores, plus the tests of step 6):
  1. card data, then `go build ./...`
  2. unit tests (dirac, its rule coverage, architecture rules, the card translator), the rules scenario suite,
     and the quick and pinned-game tests of dirac/oracle
  3. random games, dirac against gorge at every decision: synthetic MH3, Foundations, Bloomburrow, OTJ and MKM decks,
     real MH3 and Foundations draft decks (REAL_LISTS; together they hold every draftable card), on a seed drawn fresh for this run
  4. the reviewed card claims (tools/preme/claims.json) and the imported rules scenarios, set beside the base: tools/card_behaviour.py
  5. the added lines, for habits that have broken card code before (tools/card_spec.py audit)
  6. gorge's own tests of every ./engine/... package the change touches (engine/rules alone is about 12 minutes)
--all adds gorge's recorded-game replays (scripts/replays.sh quick) and its short oracle set
(scripts/ci-sentinels.sh), about 10 more minutes.

A failure counts against the change unless the same test, or the same recorded game, fails the same way on the base
(--base, default: where HEAD left top/main, or gorge/claude/arena-next for an old engine branch). Those are listed as already broken, never hidden (what each is:
tools/ENGINE_CHECK_KNOWN.md). Anything that
cannot be compared (crash, hang, build error, a card the base doesn't have) counts against the change. So does a card newly
added to dirac/support/refused (--allow-refused "Name" if meant). To check the base itself, say so with --base HEAD.

Not run here: gorge's tests of packages the change doesn't touch, so a rule broken alike in both engines is seen only where
a card claim or a changed package's test covers it; a game that hits a known divergence stops there, unchecked past it.

Exit 0: nothing new. 1: new failures. 2: the check itself could not run. The seed is printed first; --seed replays it.
"""
import argparse
import collections
import concurrent.futures
import csv
import gzip
import json
import os
import random
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Every deck of a list; a set whose cards the engine has gained since needs a newer list (DRAFTABLE below catches that)
REAL_LISTS = {"mh3": ROOT / "organic/pools/bo1-dec27/mh3.tsv.gz", "fdn": ROOT / "organic/pools/bo1-dec27/fdn.tsv.gz"}
DRAFTABLE = ROOT / "organic/boosters"       # <SET>.tsv: the cards a booster can hold; the real decks of every run hold them all
BASE_REFS = ("origin/gorge/claude/arena-next", "gorge/claude/arena-next")
TOP_REFS = ("origin/top/main", "private/top/main", "top/main")        # for the engine as a folder of the one repository
SURFACES = ("full", "autopay")
# (synthetic pool, pairs); each is played on both surfaces
SYNTH = (("std-mh3", 1000), ("std-fdn", 300), ("std-blb", 300), ("std-otj", 300), ("std-mkm", 300))
REAL = (("mh3", 1500), ("fdn", 750))        # (real deck list, pairs), both surfaces
TUNED_SEEDS = {1, 101, 102}
# failing games replayed per run to tell old from new; a healthy engine has a handful, a broken one hundreds
MAX_REPLAYS = 25
# refused match-ups as a share of a synthetic pool's pairs: healthy pools reach about 0.2
MAX_REFUSED = 0.35
# std-mh3 against the base: one new card re-deals every deck, which alone moves refusals by up to about 40 in 1000
REFUSED_MARGIN, CAPACITY_MARGIN = 60, 5
UNIT = ["./dirac", "./dirac/crcoverage", "./internal/archtest", "./dirac/kgen", "./dirac/oracle/scensuite"]
# needs a 386 toolchain run of its own; scripts/dirac-gate.sh leaves it out too
UNIT_SKIP = "^TestEngineCompilesFor32Bit$"


class CheckError(Exception):
    """The check could not run (exit 2), as opposed to the engine failing it."""


def run(cmd, cwd, log, env=None, timeout=3600):
    """Run cmd with its output in log; returns (exit code, output)."""
    env = dict(os.environ if env is None else env)
    env.pop("DIRAC_UPDATE_SCENBRIDGE", None)
    env.pop("GORGE_CARDS", None)
    if (Path(cwd) / "dirac").is_dir():
        env["GORGE_CARDS"] = str(Path(cwd) / ".cards")
    with open(log, "w") as f:
        try:
            rc = subprocess.run(cmd, cwd=cwd, env=env, stdout=f, stderr=subprocess.STDOUT, timeout=timeout).returncode
        except subprocess.TimeoutExpired:
            rc = 124
            f.write(f"\nengine_check: timed out after {timeout} s\n")
    return rc, Path(log).read_text(errors="replace")


# ---- go test ---------------------------------------------------------------

def test_blocks(out):
    """{test: (PASS, FAIL or SKIP, what it said)} from `go test` output, with or without -v."""
    said, result, current = {}, {}, None
    for line in out.splitlines():
        run_line = re.match(r"=== (?:RUN|CONT|NAME)\s+(\S+)", line)
        end = re.match(r"\s*--- (FAIL|PASS|SKIP): (\S+)", line)
        if run_line:
            current = run_line[1]
        elif end:
            current = end[2]
            result[current] = end[1]
        elif current and line.startswith(" "):
            # temp folders and durations differ between two runs of the same failure
            said.setdefault(current, []).append(re.sub(r"/(tmp|home)/\S+/|\(?\b\d+(\.\d+)?s\b\)?", "", line.strip()))
        # a line the test itself prints has no indentation and doesn't end its message
    return {n: (r, "\n".join(said.get(n, []))) for n, r in result.items()}


def failed_tests(out):
    """{name of each failing test: what it said}, and whether the run also failed in a way no name covers."""
    blocks = test_blocks(out)
    said = {n: text for n, (result, text) in blocks.items() if result == "FAIL"}
    # a parent that only reports its failing subtests says nothing of its own
    said = {n: text for n, text in said.items() if text or not any(o.startswith(n + "/") for o in said)}
    unnamed = bool(re.search(r"^(panic:|fatal error:|# |signal: |exit status )|\[build failed\]|\[setup failed\]|test timed out|engine_check: timed out", out, re.M))
    return said, unnamed or not said


def run_go_tests(tree, pkg, log, pattern=None, skip=None, verbose=False):
    cmd = ["go", "test", "-count=1", "-timeout", "30m"]
    if verbose:
        cmd.append("-v")
    if pattern:
        cmd += ["-run", pattern]
    if skip:
        cmd += ["-skip", skip]
    return run([*cmd, pkg], tree, log)


# ---- kfuzz -----------------------------------------------------------------

SUMMARY = re.compile(r"^\S+: (\d+) games \((\d+) refused-card, (\d+) refused-pair, (\d+) error\), \d+ clean, (\d+) divergent, "
                     r"(\d+) unmodelled .*?, \d+ capacity .*?, (\d+) hang", re.M)


def kfuzz_summary(out):
    m = SUMMARY.search(out)
    if not m:
        return None
    return dict(zip(("games", "refused_card", "refused_pair", "error", "divergent", "unmodelled", "hang"), map(int, m.groups())))


def replay_signature(rc, out):
    """How a replayed game failed, in full, or None: clean, or the replay itself went wrong (which is never "as before")."""
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if rc == 1 and line.startswith("divergence at"):
            return "\n".join(lines[i:])
        # a game the engine gave up on (a rule it doesn't model) replays with exit 0; the line before has the decision
        if rc == 0 and re.match(r"repro: stall .*\(unmodelled=true\)$", line):
            return "\n".join(lines[max(i - 1, 0):i + 1])
    return None


class Base:
    """The base commit, checked out and built only when something needs comparing."""

    def __init__(self, gorge, commit, work):
        self.gorge, self.commit, self.work = gorge, commit, work
        self.tree, self.failed = None, False
        self.lock = threading.Lock()

    def get(self):
        with self.lock:
            return self._get()

    def _get(self):
        if self.commit is None or self.failed:
            return None
        if self.tree is None:
            print(f"  building the base {self.commit[:10]} to compare...", flush=True)
            tree = self.work / "base"
            engine = tree / prefix(self.gorge)
            steps = [(["git", "worktree", "add", "--detach", str(tree), self.commit], self.gorge),
                     ([sys.executable, str(ROOT / "tools/engine_cards.py"), str(engine)], ROOT),
                     (["go", "build", "-o", str(self.work / "kfuzz.base"), "./dirac/oracle/cmd/kfuzz"], engine)]
            for i, (cmd, cwd) in enumerate(steps):
                rc, _ = run(cmd, cwd, self.work / f"base-setup-{i}.log")
                if rc:
                    print(f"  base did not build (log {self.work}/base-setup-{i}.log): every failure counts as new")
                    self.failed = True
                    return None
            self.tree = engine
        return self.tree

    def close(self):
        if (self.work / "base").exists():
            subprocess.run(["git", "worktree", "remove", "--force", str(self.work / "base")], cwd=self.gorge, capture_output=True)


class Report:
    def __init__(self):
        self.new, self.old, self.skipped, self.notes, self.tree = [], [], [], [], ""


def check_tests(gorge, base, rep, work, label, pkg, pattern=None, skip=None, must_pass=()):
    """must_pass: tests that have to report PASS, so that one skipped or gone does not read as green."""
    t = time.time()
    rc, out = run_go_tests(gorge, pkg, work / f"test-{label}.log", pattern, skip, verbose=bool(must_pass))
    blocks = test_blocks(out)
    # gorge's own self-play deck pools are not in the checkout, so a few tests skip on every machine without them
    no_pool = sorted(n for n in must_pass if blocks.get(n, ("", ""))[0] == "SKIP" and "deck pool" in blocks[n][1])
    missing = sorted(n for n in must_pass if blocks.get(n, ("", ""))[0] not in ("PASS", "FAIL") and n not in no_pool)
    print(f"  {label}: {'ok' if rc == 0 and not missing else 'FAILED'} ({time.time() - t:.0f} s)", flush=True)
    if no_pool:
        rep.skipped.append(f"{label}: {len(no_pool)} tests that need a deck pool this machine doesn't have ({', '.join(no_pool[:3])} ...)")
    if missing:
        rep.new.append(f"{label}: skipped or not run: {', '.join(missing[:8])}{' ...' if len(missing) > 8 else ''}")
    if rc == 0:
        return
    names, unnamed = failed_tests(out)
    if unnamed:
        rep.new.append(f"{label}: did not finish cleanly (crash, build failure or timeout), see {work}/test-{label}.log")
    before = {}
    tree = base.get() if names else None
    if tree:
        top = "|".join(sorted({n.split("/")[0] for n in names}))
        brc, bout = run_go_tests(tree, pkg, work / f"test-{label}.base.log", f"^({top})$", skip, verbose=bool(must_pass))
        if brc:
            before = failed_tests(bout)[0]
    for n in sorted(names):
        line = f"{label}: {n}  [cd GORGE && go test -run '^{n.split('/')[0]}$' {pkg}]"
        (rep.old if names[n] and before.get(n) == names[n] else rep.new).append(line)


def check_all_tests(gorge, base, rep, work):
    for pkg in UNIT:
        suite = ["TestScenarioBridgeSuite"] if pkg.endswith("scensuite") else []
        check_tests(gorge, base, rep, work, pkg.removeprefix("./").replace("/", "-"), pkg, skip=UNIT_SKIP, must_pass=suite)
    tier = gorge / "dirac/oracle/testdata/fasttier.txt"
    names = [n.strip() for n in tier.read_text().splitlines() if n.strip() and not n.startswith("#")] if tier.exists() else []
    if not names:
        rep.new.append(f"the list of quick tests is missing or empty: {tier}")
    # the pins a Go test drives by their file names, as scripts/dirac-gate.sh finds them
    pins = {re.sub(r"__.*|(\.\d+)?\.json$", "", p.name) for p in (gorge / "dirac/oracle/testdata/pins").glob("*.json")}
    rc, listed = run(["go", "test", "-list", ".", "./dirac/oracle"], gorge, work / "test-oracle-list.log")
    exists = set(re.findall(r"^Test\S*$", listed, re.M))
    if rc or not exists:
        rep.new.append(f"the oracle tests cannot be listed, see {work}/test-oracle-list.log")
        return
    gone = sorted(set(names) - exists)
    if gone:
        rep.new.append(f"the quick list names tests that no longer exist: {', '.join(gone[:8])}")
    names = {*names, *(pins & exists), "TestPinManifest", "TestPinManifestCoversOldPins", "TestChoosesHaveNoOther"} & exists
    check_tests(gorge, base, rep, work, "oracle-quick-and-pinned", "./dirac/oracle", pattern=f"^({'|'.join(sorted(names))})$", must_pass=names)


def fuzz_runs(work, seed):
    """[(label, kernel arguments, run arguments)] for every random-game run."""
    runs = []
    for surface in SURFACES:
        for pool, pairs in SYNTH:
            runs.append((f"{pool} {surface}", ["-synth", pool], ["-pairs", str(pairs), "-surface", surface]))
    for surface in SURFACES:
        for s, pairs in REAL:
            kernel = ["-kernel", "fdn", "-set", "fdnblbmh3", "-decks", str(work / s / "decks")]
            runs.append((f"real {s} {surface}", kernel, ["-pairs-file", str(work / s / "pairs.tsv"), "-pairs", str(pairs), "-surface", surface]))
    return runs


def deal(rows, n, draftable, rng):
    """n real decks at random. A draftable card that none of them holds takes a random deck that does in place of a random one, so
    that every card is in a deck of every run. Fails if no deck of the list holds a card: the list is older than the engine."""
    names = [{e.split(" ", 1)[1] for e in r["cards"].split("|")} for r in rows]
    never = sorted(draftable - set().union(*names))
    if never:
        raise CheckError(f"no real deck holds {len(never)} draftable cards ({', '.join(never[:5])}): the deck list is out of date")
    pick = rng.sample(range(len(rows)), n)
    held = collections.Counter(c for i in pick for c in names[i])
    for card in sorted(draftable):
        if held[card]:
            continue
        new = rng.choice(sorted({i for i, c in enumerate(names) if card in c} - set(pick)))
        for at in rng.sample(range(n), n):              # not a deck that is the only one with some card
            if all(held[c] > 1 or c in names[new] for c in names[pick[at]] & draftable):
                break
        else:
            raise CheckError(f"no room for a deck with {card}")
        held.subtract(names[pick[at]])
        held.update(names[new])
        pick[at] = new
    return [rows[i] for i in pick]


def write_real_decks(work, seed):
    """Deals each real list's decks for this seed as kfuzz deck files and a pairs file."""
    for s, pairs in REAL:
        path = REAL_LISTS[s]
        if not path.exists():
            raise CheckError(f"no deck list {path}")
        with gzip.open(path, "rt") as f:
            rows = list(csv.DictReader(f, delimiter="\t"))
        with open(DRAFTABLE / f"{s.upper()}.tsv", newline="") as f:
            draftable = {r["card"] for r in csv.DictReader(f, delimiter="\t")}
        pick = deal(rows, 2 * pairs, draftable, random.Random(f"{seed}-{s}"))
        decks = work / s / "decks"
        decks.mkdir(parents=True)
        for r in pick:
            cards = [{"name": n, "count": int(c)} for c, n in (e.split(" ", 1) for e in r["cards"].split("|"))]
            (decks / f"{r['deck']}.json").write_text(json.dumps({"name": r["deck"], "cards": cards}))
        (work / s / "pairs.tsv").write_text("".join(f"{a['deck']}\t{b['deck']}\n" for a, b in zip(pick[::2], pick[1::2])))


def verdict_extras(rc, out):
    """What kfuzz's own verdict counts beyond the summary line (options with no name, for one), or why it can't be read."""
    m = re.search(r"^absolute: (OK|FAIL: (.*))$", out, re.M)
    if not m or rc not in (0, 1) or (rc == 0) != (m[1] == "OK"):
        return f"no verdict (exit {rc})"
    other = [w for w in (m[2] or "").split(", ") if w and not re.match(r"\d+ (divergent|unmodelled|hang|error)", w)]
    return ", ".join(other) or None


def capacity(out):
    m = re.search(r"(\d+) capacity ", out)
    return int(m[1]) if m else 0


def check_fuzz(gorge, base, rep, work, seed, workers, engine_changed, allowed):
    kfuzz = work / "kfuzz"
    write_real_decks(work, seed)
    for label, kernel, args in fuzz_runs(work, seed):
        name = label.replace(" ", "-")
        out_dir = work / f"repro-{name}"
        common = [*args, "-seed", str(seed), "-mulligans", "1", "-absolute", "-keep-going", "-shrink", "0", "-workers", str(workers)]
        t = time.time()
        rc, out = run([str(kfuzz), *kernel, *common, "-out", str(out_dir), "-v"], gorge, work / f"fuzz-{name}.log")
        s = kfuzz_summary(out)
        again = f"cd GORGE && go run ./dirac/oracle/cmd/kfuzz {' '.join(kernel)} {' '.join(common)}"
        if s is None or s["games"] == 0:
            print(f"  {label}: DID NOT RUN", flush=True)
            rep.new.append(f"{label}: no games played, see {work}/fuzz-{name}.log")
            continue
        bad = s["divergent"] + s["unmodelled"] + s["hang"] + s["error"]
        print(f"  {label}: {s['games']} games, {bad} failing ({time.time() - t:.0f} s)", flush=True)
        if s["hang"] or s["error"]:
            rep.new.append(f"{label}: {s['hang']} hung and {s['error']} errored games  [{again}]")
        extra = verdict_extras(rc, out)
        if extra:
            rep.new.append(f"{label}: {extra}, see {work}/fuzz-{name}.log  [{again}]")
        # games quietly given up: on MH3's synthetic pool, set beside the base; elsewhere only if there are many
        if engine_changed and label == "std-mh3 full":
            _, bout = run([str(work / "kfuzz.base"), *kernel, *common], base.tree, work / f"fuzz-{name}.base.log") if base.get() else (1, "")
            b = kfuzz_summary(bout)
            if not b:
                rep.new.append(f"{label}: refused and stalled games could not be compared with the base")
            elif (s["refused_pair"] + s["refused_card"] > b["refused_pair"] + b["refused_card"] + REFUSED_MARGIN
                  or capacity(out) > capacity(bout) + CAPACITY_MARGIN or s["games"] < b["games"] - REFUSED_MARGIN):
                rep.new.append(f"{label}: fewer games checked than on the base: played {s['games']} (base {b['games']}), refused "
                               f"{s['refused_pair'] + s['refused_card']} (base {b['refused_pair'] + b['refused_card']}), "
                               f"capacity stalls {capacity(out)} (base {capacity(bout)})  [{again}]")
        if not label.startswith("real ") and s["refused_pair"] + s["refused_card"] > MAX_REFUSED * int(args[1]):
            rep.new.append(f"{label}: {s['refused_pair'] + s['refused_card']} of {args[1]} match-ups refused  [{again}]")
        if capacity(out) > s["games"] // 50:
            # some healthy pools stall this often (std-otj up to 11 in 300), so set the same games beside the base
            _, bout = run([str(work / "kfuzz.base"), *kernel, *common], base.tree, work / f"fuzz-{name}.base.log") if base.get() else (1, "")
            stalls = capacity(out)
            before = capacity(bout) if kfuzz_summary(bout) else None
            line = f"{label}: {stalls} of {s['games']} games ran out of room (base: {before})  [{again}]"
            (rep.old if before is not None and stalls <= before + CAPACITY_MARGIN else rep.new).append(line)
        repros = sorted(p for p in out_dir.glob("*.repro.json") if re.match(r"(divergent|unmodelled)-", p.name)) if out_dir.exists() else []
        if len(repros) < s["divergent"] + s["unmodelled"]:
            rep.new.append(f"{label}: {s['divergent']} divergent and {s['unmodelled']} unmodelled games, only {len(repros)} recorded  [{again}]")
        if len(repros) > MAX_REPLAYS:
            rep.new.append(f"{label}: {len(repros) - MAX_REPLAYS} more failing games, not compared with the base, in {out_dir}  [{again}]")
        for p in repros[:MAX_REPLAYS]:
            replay = [*kernel[:4 if kernel[0] == "-kernel" else 2], "-repro", str(p)]
            if kernel[0] == "-kernel":
                replay += ["-decks", str(work / label.split()[1] / "decks")]
            hrc, hout = run([str(kfuzz), *replay], gorge, p.with_suffix(".head.log"), timeout=600)
            head_sig, base_sig = replay_signature(hrc, hout), None
            if head_sig and base.get():
                brc, bout = run([str(work / "kfuzz.base"), *replay], base.tree, p.with_suffix(".base.log"), timeout=600)
                base_sig = replay_signature(brc, bout)
            how = head_sig.splitlines()[0] if head_sig else "the replay is clean: not repeatable"
            line = f"{label}, {p.name}: {how}  [kfuzz {' '.join(replay)}]"
            (rep.old if head_sig and head_sig == base_sig else rep.new).append(line)
        refused = s["refused_card"] + s["refused_pair"]
        if label.startswith("real ") and refused:
            # these decks were built from cards the engine plays: a refusal the base doesn't make is a lost card
            before = None
            if base.get():
                _, bout = run([str(work / "kfuzz.base"), *kernel, *common], base.tree, work / f"fuzz-{name}.base.log")
                b = kfuzz_summary(bout)
                before = b and b["refused_card"] + b["refused_pair"]
            line = f"{label}: {refused} real match-ups refused (base: {before})  [{again}]"
            # a card the change means to refuse takes its match-ups with it: for the reader, not a verdict
            (rep.old if before is not None and refused <= before else rep.notes if allowed else rep.new).append(line)


def check_cards(gorge, base, rep, work):
    """The reviewed card claims. A claim's open issue is accepted only if the base fails it the same way."""
    import card_behaviour as cards  # it uses this file's helpers
    t = time.time()
    try:
        claims = cards.load_claims()
        new, old, notes, good = cards.compare(gorge, base.get(), work / "cards", claims)
    except cards.RunnerError as e:
        print("  card claims: DID NOT RUN", flush=True)
        rep.new.append(f"card claims: {e}")
        return
    print(f"  card claims: {good} of {len(claims)} verified, {len(new)} failures ({time.time() - t:.0f} s); {work}/cards/report.tsv", flush=True)
    for lines, to in ((new, rep.new), (old, rep.old), (notes + cards.dropped(claims), rep.notes)):
        to += [f"card claims: {line}" for line in lines]


def check_audit(gorge, commit, rep):
    """Read the added lines for habits that have broken card code before. Only matching a card's English text fails the check."""
    if commit is None:
        return
    import card_spec
    try:
        findings = card_spec.audit_repo(gorge, base=commit, head=None, strict=True)
    except ValueError as e:    # a bad line in the register: the notes are lost, the verdict isn't the audit's to give
        print("  hygiene audit: DID NOT RUN", flush=True)
        rep.notes.append(f"hygiene audit: {e}")
        return
    except RuntimeError as e:
        print("  hygiene audit: DID NOT RUN", flush=True)
        rep.new.append(f"hygiene audit: {e}")
        return
    errs = [f for f in findings if f["severity"] == "error"]
    warns = [f for f in findings if f["severity"] != "error"]
    print(f"  hygiene audit: {len(errs)} errors, {len(warns)} warnings", flush=True)
    for f in findings:
        loc = f"{f['file']}:{f['line']}" if f["line"] else f["file"]
        line = f"hygiene audit: [{f['rule']}] {loc}: {f['message']}"
        (rep.new if f["severity"] == "error" else rep.notes).append(line)


def engine_packages(gorge, commit):
    """The ./engine/... packages that hold a file changed since commit, uncommitted and new files included. A file that
    is not Go (test data, a register, a lock) belongs to the nearest folder above it that has Go files."""
    names = (git(gorge, "diff", "--name-only", "--no-renames", commit) or "").splitlines()
    names += (git(gorge, "ls-files", "--others", "--exclude-standard") or "").splitlines()
    found = set()
    for name in names:
        parts = name.split("/")
        if parts[0] != "engine" or name.endswith(".md"):
            continue
        folder = parts[:parts.index("testdata")] if "testdata" in parts else parts[:-1]
        if not name.endswith(".go"):
            while len(folder) > 1 and not any((gorge / "/".join(folder)).glob("*.go")):
                folder = folder[:-1]
        if any((gorge / "/".join(folder)).glob("*.go")):
            found.add("./" + "/".join(folder))
    return sorted(found)


def git(gorge, *args):
    """What git says in the engine's folder, or None. A diff names files from there and leaves out the rest of the repository."""
    if args[0] == "diff":
        args = ("diff", "--relative", *args[1:])
    r = subprocess.run(["git", *args], cwd=gorge, capture_output=True, text=True)
    return r.stdout.rstrip() if r.returncode == 0 else None


def prefix(gorge):
    """Where the engine is in its repository: "" for a checkout of its own, else its folder with a slash."""
    return git(gorge, "rev-parse", "--show-prefix") or ""


def uncommitted(gorge):
    """The `git status --porcelain` lines of the engine's own files, named from its folder."""
    out, pre = git(gorge, "status", "--porcelain", "--no-renames", "--", "."), prefix(gorge)
    return [ln[:3] + ln[3:].replace(pre, "", 1) for ln in (out or "").splitlines()]


def refused_names(gorge, rev=None):
    """The cards dirac refuses by name, in the working tree or at a commit."""
    if rev is None:
        text = "\n".join(p.read_text() for p in sorted((gorge / "dirac/support/refused").rglob("*")) if p.is_file())
    else:
        text = git(gorge, "grep", "-h", '"card":', rev, "--", "dirac/support/refused") or ""
    return set(re.findall(r'"card": "(.*)",?', text))


def base_commit(gorge, ref):
    if ref == "none":
        return None
    pre = prefix(gorge)
    for r in [ref] if ref else TOP_REFS if pre else BASE_REFS:
        c = git(gorge, "merge-base", r, "HEAD")
        if c and pre and git(gorge, "cat-file", "-e", f"{c}:./go.mod") is None:
            raise CheckError(f"the base {c[:10]} has no {pre}: it is from before the engine moved into this repository. Give --base a commit that has it")
        if c:
            return c
    if ref:
        raise CheckError(f"no common commit with --base {ref}")
    return None


def check(gorge, a, work):
    seed = a.seed
    if seed is None:
        seed = secrets.randbelow(2**31)
        while seed in TUNED_SEEDS:
            seed = secrets.randbelow(2**31)
    head = git(gorge, "rev-parse", "HEAD")
    if head is None:
        raise CheckError(f"{gorge} is not a git checkout")
    status = uncommitted(gorge)
    dirty = " + uncommitted changes" if status else ""
    commit = base_commit(gorge, a.base)
    print(f"engine_check: seed {seed}, head {head[:10]}{dirty}, base {commit[:10] if commit else 'none'}; logs in {work}", flush=True)
    if commit == head and not dirty and a.base != "HEAD":
        raise CheckError("HEAD is already on the base, so there is nothing to measure against: pass --base COMMIT (before the change), or --base HEAD to survey this engine")
    changed = (git(gorge, "diff", "--name-only", commit) or "").splitlines() + [line[3:] for line in status] if commit else []
    engine_changed = any(f.endswith((".go", ".json", ".tsv", ".txt")) and not f.endswith("_test.go") and "/testdata/" not in f for f in changed) or "Makefile" in changed
    rep, base, start = Report(), Base(gorge, commit, work), time.time()
    rep.tree = f"head {head[:10]}{dirty}, base {commit[:10] if commit else 'none'}"
    lost = refused_names(gorge) - (refused_names(gorge, commit) if commit else set()) - set(a.allow_refused)
    if commit and lost:
        rep.new.append(f"newly refused by name: {', '.join(sorted(lost))}  [--allow-refused NAME if meant]")
    for f in sorted({f for f in changed if "baseline" in f}):
        rep.notes.append(f"{f} changed: the check holds the run to it, so read its diff")
    try:
        print("build", flush=True)
        for label, cmd, cwd in (("card data", [sys.executable, str(ROOT / "tools/engine_cards.py"), str(gorge)], ROOT),
                                ("go build", ["go", "build", "./..."], gorge),
                                ("kfuzz", ["go", "build", "-o", str(work / "kfuzz"), "./dirac/oracle/cmd/kfuzz"], gorge)):
            t = time.time()
            rc, out = run(cmd, cwd, work / f"build-{label.replace(' ', '-')}.log")
            if rc:
                print(out[-3000:])
                rep.new.append(f"{label} failed, see {work}/build-{label.replace(' ', '-')}.log")
                return report(rep, seed, start, a)
            print(f"  {label}: ok ({time.time() - t:.0f} s)", flush=True)
        if uncommitted(gorge) != status:
            rep.new.append("building changed files in the checkout (git status): commit what it regenerated, then run again")

        # side by side: the games use every core, the unit tests are mostly one package running serially
        print("random games and tests", flush=True)
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            tests = pool.submit(check_all_tests, gorge, base, rep, work)
            check_fuzz(gorge, base, rep, work, seed, a.workers, engine_changed, a.allow_refused)
            tests.result()
        check_cards(gorge, base, rep, work)
        check_audit(gorge, commit, rep)
        # after the games, not beside them: engine/rules takes gigabytes to compile and every core to run
        for pkg in engine_packages(gorge, commit) if commit else []:
            check_tests(gorge, base, rep, work, pkg.removeprefix("./").replace("/", "-"), pkg)

        for label, script, args in (("replays", "scripts/replays.sh", ["quick"]), ("sentinels", "scripts/ci-sentinels.sh", ["0", "1", "4"])):
            if not a.all:
                rep.skipped.append(f"{label} (--all runs them)")
            elif not (gorge / script).exists():
                rep.new.append(f"{label}: --all asked for it and this engine has no {script}")
            else:
                t = time.time()
                # the whole recorded sets are meant here: an engine may stop a whole run that does not say so
                whole = {**os.environ, "DIRAC_ORACLE_WHOLE": "1"}
                rc, out = run(["bash", script, *args], gorge, work / f"{label}.log", env=whole)
                print(f"  {label}: {'ok' if rc == 0 else 'FAILED'} ({time.time() - t:.0f} s)", flush=True)
                if rc:
                    (names, unnamed), before = failed_tests(out), {}
                    if names and base.get() and (base.tree / script).exists():
                        before = failed_tests(run(["bash", script, *args], base.tree, work / f"{label}.base.log", env=whole)[1])[0]
                    if unnamed or re.search(r"no PASS from|::error::", out):
                        rep.new.append(f"{label}: a test crashed or did not run, see {work}/{label}.log")
                    for n in sorted(names):
                        (rep.old if names[n] and before.get(n) == names[n] else rep.new).append(f"{label}: {n}, see {work}/{label}.log")
        return report(rep, seed, start, a)
    finally:
        base.close()


def report(rep, seed, start, a):
    print()
    rep.new.sort(key=lambda line: ".repro.json" in line)  # tests and summaries before single games
    for title, lines in (("ALREADY BROKEN ON THE BASE (not from this change; still worth fixing)", rep.old),
                         ("NEW FAILURES", rep.new), ("CHECK BY HAND", rep.notes), ("NOT RUN", rep.skipped)):
        if lines:
            print(f"{title}:")
            for line in lines[:40]:
                print(f"  {line}")
            if len(lines) > 40:
                print(f"  ... and {len(lines) - 40} more")
    print(f"engine_check: {'FAIL' if rep.new else 'PASS'}: {len(rep.new)} new, {len(rep.old)} already on the base; "
          f"seed {seed} (--seed {seed} replays the same games); {rep.tree}; {(time.time() - start) / 60:.1f} min")
    return 1 if rep.new else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("gorge", type=Path, help="the engine checkout to check")
    p.add_argument("--base", help="commit or branch the change is measured against ('none': every failure is new)")
    p.add_argument("--seed", type=int, help="replay a run's games")
    p.add_argument("--allow-refused", action="append", default=[], metavar="NAME", help="a card this change means to refuse")
    p.add_argument("--all", action="store_true", help="also replay the recorded games and run the short oracle set")
    p.add_argument("--workers", type=int, default=os.cpu_count() or 4)
    a = p.parse_args(argv)
    gorge = a.gorge.resolve()
    if not (gorge / "dirac").is_dir():
        print(f"engine_check: {gorge} has no dirac/", file=sys.stderr)
        return 2
    work = Path(tempfile.mkdtemp(prefix="engine-check-"))
    try:
        return check(gorge, a, work)
    except Exception as e:  # anything the check itself got wrong is "could not run", never a verdict on the engine
        if not isinstance(e, CheckError):
            traceback.print_exc()
        print(f"engine_check: could not run: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
