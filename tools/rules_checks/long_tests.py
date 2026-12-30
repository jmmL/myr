#!/usr/bin/env python3
"""The long tests of dirac/oracle (about 4,400: recorded games, deliberate rule breaks, long random games), split into parts.

    python3 tools/rules_checks/long_tests.py ENGINE [--part I/K] [--only NAME ...] [--list] [--out FOLDER]

ENGINE is an engine checkout with its card tables made (tools/engine_cards.py). long_tests.tsv names the 308 parts, how long each
took and which failed on 30 Dec 2026 (engine 31dfb734c8); all of them take 3.5 to 5.5 hours on 4 cores. --part shares them over K machines by
time, --only plays the named parts, --list only checks that every test is in a part. Tests in no part are run as one more, "new".
A part that has finished for the same test program and card tables is not played again, so a stopped run can go on with the same command.
Exit 1 for a test that fails and did not before, that is gone, that did not finish, or that skips for any reason but the missing
deck pool (the test is in dirac/oracle/testdata/poolskips.txt and says so). Never run it beside other heavy work: a loaded machine
makes tests time out falsely. Never remake the engine's card tables while it runs.
"""
import argparse, concurrent.futures as cf, csv, hashlib, os, pathlib, re, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from engine_check import test_blocks  # noqa: E402


def judge(text, rc, want, before, pool_only):
    """What is newly wrong in a part's log: tests that fail and didn't, that never ended, or that skip though no missing deck pool explains it."""
    said = {t: r for r, t in re.findall(r"^--- (FAIL|PASS|SKIP): (\S+)", text, re.M)}
    out = {f"{t} fails" for t, r in said.items() if r == "FAIL" and t not in before}
    out |= {f"{t} did not finish" for t in want if t not in said}
    why = {t: s for t, (_, s) in test_blocks(text).items()}
    out |= {f"{t} skips" for t, r in said.items() if r == "SKIP" and not (t in pool_only and re.search("deck pool|pool tree", why.get(t, "")))}
    if rc not in (0, 1) or re.search(r"^(panic:|fatal error:|signal: )", text, re.M):
        out.add(f"the program broke off (exit {rc})")
    elif rc and "FAIL" not in said.values():
        out.add(f"exit {rc} with no failing test")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("engine", type=pathlib.Path)
    ap.add_argument("--part", default="1/1")
    ap.add_argument("--only", nargs="+")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("/tmp/long_tests"))
    a = ap.parse_args()
    eng, out = a.engine.resolve(), a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    exe = out / "oracle.test"
    subprocess.run(["go", "test", "-c", "-o", exe, "./dirac/oracle"], cwd=eng, check=True)
    csv.field_size_limit(10**7)
    with (HERE / "long_tests.tsv").open() as fh:
        parts = list(csv.DictReader(fh, delimiter="\t"))
    where = eng / "dirac/oracle"
    names = subprocess.run([exe, "-test.list", "."], cwd=where, capture_output=True, text=True, check=True).stdout.split()
    known = [re.compile(p["tests"]) for p in parts]
    names = [n for n in names if n.startswith("Test")]
    new = [n for n in names if not any(r.search(n) for r in known)]
    print(f"{len(names)} tests in {len(parts)} parts; in no part: {', '.join(new) or 'none'}", flush=True)
    gone = [n for p in parts for n in re.findall(r"\w+", p["tests"]) if n not in names]
    if gone:
        print(f"GONE from the engine: {', '.join(gone)}")
    if new:
        parts.append({"part": "new", "seconds": "600", "failed_before": "", "tests": f"^({'|'.join(new)})$"})
    if a.list:
        return 1 if gone else 0
    parts.sort(key=lambda p: -int(p["seconds"]))
    if a.only and set(a.only) - {p["part"] for p in parts}:
        sys.exit(f"no such part: {', '.join(sorted(set(a.only) - {p['part'] for p in parts}))}")
    pool_only = set((where / "testdata/poolskips.txt").read_text().split())
    if a.only:
        parts = [p for p in parts if p["part"] in a.only]
    else:
        i, k = map(int, a.part.split("/"))
        load = [[0, []] for _ in range(k)]
        for p in parts:
            low = min(load, key=lambda x: x[0])
            low[0] += int(p["seconds"])
            low[1].append(p)
        parts = load[i - 1][1]
    logs = out / hashlib.sha256(exe.read_bytes() + (eng / ".cards/cards.lock").read_bytes() + "".join(sorted(f"{p.name}{p.stat().st_mtime_ns}" for p in (eng / ".cards").glob("ir-*"))).encode()).hexdigest()[:12]
    logs.mkdir(exist_ok=True)
    env = {**os.environ, "GORGE_CARDS": str(eng / ".cards"), "GOMAXPROCS": "2"}

    def one(p):
        log, tmp = logs / f"{p['part']}.log", logs / f"{p['part']}.running"
        if not log.exists():
            t = time.time()
            with tmp.open("w") as fh:
                rc = subprocess.run([exe, "-test.timeout", "60m", "-test.v", "-test.run", p["tests"]], cwd=where, env=env, stdout=fh, stderr=subprocess.STDOUT).returncode
                fh.write(f"\nEXIT {rc} after {time.time() - t:.0f} s\n")
            tmp.rename(log)
        text = log.read_text(errors="replace")
        rc = int(re.findall(r"^EXIT (-?\d+)", text, re.M)[-1])
        r = re.compile(p["tests"])
        worse = judge(text, rc, [n for n in names if r.search(n)], set(filter(None, p["failed_before"].split(","))), pool_only)
        print(f"{p['part']}: {'NEW: ' + ', '.join(sorted(worse)) if worse else 'fails as before' if rc else 'pass'}", flush=True)
        return len(worse)

    with cf.ThreadPoolExecutor(max(1, (os.cpu_count() or 4) * 3 // 4)) as ex:
        n = sum(ex.map(one, parts)) + len(gone)
    print(f"{len(parts)} parts, {n} new failures; logs in {logs}")
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
