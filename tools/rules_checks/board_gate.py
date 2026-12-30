#!/usr/bin/env python3
"""Random-board gate: is any board faulty on this engine that was sound on the last accepted one?

    python3 tools/rules_checks/board_gate.py ENGINE [--quick] [--out FOLDER]

ENGINE is an engine checkout with its card tables made (tools/engine_cards.py). It plays the same random boards as the stored
results in board_gate/ (engine f3edc01445): 12,000 from the MH3 card list (seed 909), 12,000 more (seed 910) and 20,000 from
real MH3 draft decks (seed 911). On each board every play the bot is offered is made on both engines and compared; dirac's
own menu is also checked for plays that crash or can't be completed. About 22 minutes on 4 cores; --quick plays the first
1,000 of each, about a minute and a half. Exit 1 if a board is newly faulty, or if fewer boards were
really compared than in the stored run (boards missing, refused or not dealt, or decisions down by a twentieth). A known faulty
board counts as new when its fault is another one, and so does a board whose start the engines newly disagree on. Boards
still faulty with the same fault are the known faults. Two faults are told apart by their kind and card names only, and a
known faulty board that is now refused counts as gone: a rise in boards not compared is what shows it.
"""
import argparse, collections, gzip, json, os, pathlib, re, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
TOP = HERE.parent.parent
CARDS = TOP / "organic/boosters/MH3.tsv"
DECKS = TOP / "organic/pools/bo1-dec26-trial/mh3.tsv.gz"
# name, seed, boards, real decks?, and (decisions, boards not compared) of the stored engine: all boards, the first 1,000
RUNS = [("seed909-12000", 909, 12000, False, (231298, 170), (19958, 14)), ("seed910-12000", 910, 12000, False, (231773, 162), (19476, 12)),
        ("decks911-20000", 911, 20000, True, (254659, 406), (13027, 15))]


NO_START = ("the starts differ", "not ")  # the board was not compared


def load(path, below):
    """{board: what was found on it}, boards that could not be compared included."""
    out = {}
    with (gzip.open if path.suffix == ".gz" else open)(path, "rt") as fh:
        for line in fh:
            x = json.loads(line)
            if x["index"] < below:
                out.setdefault(x["index"], []).append(x["sig"])
    return out


def faulty(found):
    return {i: s for i, s in found.items() if not all(x.startswith(NO_START) for x in s)}


def newly(old, new):
    """{board: what is found on it now and was not before}: a known faulty board with another fault is there too."""
    out = {i: [x for x in s if x not in old.get(i, ())] for i, s in new.items()}
    return {i: s for i, s in sorted(out.items()) if s}


def compared(line, n, decisions, unjudged):
    """What is wrong with how much a run compared, from its summary line; "" if nothing."""
    m = re.match(r"(\d+) boards, (\d+) decisions in .*?: ([^;]*)", line)
    kinds = {k: int(c) for c, k in re.findall(r"(\d+) ([a-z][a-z ]*)", m[3])} if m else {}
    if not m or sum(kinds.values()) != int(m[1]):
        return f"the summary can't be read: {line}"
    left = int(m[1]) - kinds.get("agree", 0) - kinds.get("fault", 0)
    out = [f"{m[1]} boards played, not {n}"] if int(m[1]) != n else []
    out += [f"{left} boards not compared, {unjudged} on the stored engine"] if left > unjudged else []
    out += [f"only {m[2]} decisions, {decisions} on the stored engine"] if int(m[2]) < .95 * decisions else []
    return "; ".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("engine", type=pathlib.Path)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("/tmp/board_gate"))
    a = ap.parse_args()
    eng, out = a.engine.resolve(), a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "GORGE_CARDS": str(eng / ".cards")}
    subprocess.run(["go", "build", "-o", out / "boardfuzz", "./dirac/oracle/cmd/boardfuzz"], cwd=eng, check=True)
    bad = 0
    for name, seed, boards, decks, full, first in RUNS:
        n = 1000 if a.quick else boards
        res = out / f"{name}.jsonl"
        res.unlink(missing_ok=True)
        cmd = [out / "boardfuzz", "-cards", CARDS, "-seed", str(seed), "-boards", str(n), "-for", "60m", "-out", res]
        r = subprocess.run([*cmd, *(["-decks", DECKS] if decks else [])], cwd=eng, env=env, capture_output=True, text=True)
        (out / f"{name}.txt").write_text(r.stdout + r.stderr)
        done = [ln for ln in r.stdout.splitlines() if "boards" in ln]
        if r.returncode not in (0, 1) or not done:       # 1 only means that it found something
            sys.exit(f"{name}: the board tool failed (exit {r.returncode}): {r.stderr[-800:]}")
        old, new = load(HERE / f"board_gate/{name}.jsonl.gz", n), load(res, n) if res.exists() else {}
        added = newly(old, new)
        old, new = faulty(old), faulty(new)
        print(f"{name}: {done[0].strip()}\n  faulty boards: {len(old)} before, {len(new)} now, {len(set(old) - set(new))} gone, {len(added)} NEW", flush=True)
        short = compared(done[0].strip(), n, *(first if a.quick else full))
        if short:
            print(f"  NOT A FULL COMPARISON: {short}")
            bad += 1
        for i in added:
            print(f"  NEW board {i}: {'; '.join(added[i])}" + (f" (before: {'; '.join(old[i])})" if i in old else ""))
        for k, c in collections.Counter(s for i in set(old) & set(new) for s in new[i] if s in old[i]).most_common(8):
            print(f"  still {c}: {k[:200]}")
        bad += len(added)
    print(f"{'FAIL' if bad else 'PASS'}: {bad} newly faulty boards or short runs; results in {out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
