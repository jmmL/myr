#!/usr/bin/env python3
"""Every small board: is each payable play on the bot's menu, and is each payment legal?

    python3 tools/rules_checks/small_boards.py ENGINE [--three] [--out FOLDER]

ENGINE is an engine checkout with its card tables made (tools/engine_cards.py). Three searches, run side by side:
  judge   every board of one or two mana permanents from a fixed list of 12, for every card with an unusual cost, judged by
          paycheck.py, which works out the legal plays from hand-written card facts, not from the engines' card scripts
  land    every MH3 card with a mana cost, with just enough basic lands: put a better land in place of one, and no play may disappear
  source  the same boards with one more mana source: no play may disappear
Devourer of Destiny isn't covered by the last two (its boards can't be set up); they say how many boards could not be judged.
About 3 minutes on 4 cores. --three plays the judge on every board of exactly three permanents instead (142,800, about 11 minutes).
Prints each search's findings; the full text is in OUT/*.txt. Exit 1 if a board of the first search, or more than 1 in 100 of another, could not be judged, or if a play
is offered of a card the player doesn't have. Any other finding alone doesn't
fail it: a person reads the findings, because the judge has
known false alarms (experiments/notes/rules-testing/rules-bug-search/HANDOFF.md) and some lines are legal but wasteful.
"""
import argparse, concurrent.futures as cf, json, os, pathlib, re, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
FAULT = r"== (REFUSED|MISSING|ILLEGAL|CRASH|ASKED AGAIN|DEAD PLAY)"


def strays(rows):
    """The plays offered to seat 0 of a card that isn't in its hand, on its battlefield or in its graveyard, land plays included."""
    out = []
    for r in rows:
        mine = {c["ref"] for c in (r.get("position") or {}).get("cards") or () if c["zone"] in ("hand", "battlefield", "graveyard") and c["ctrl"] == 0}
        out += [f"[{r['name']}] {p['kind']} {p['code']} {p.get('name', '')}" for p in r.get("plays") or () if p["ref"] not in mine]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("engine", type=pathlib.Path)
    ap.add_argument("--three", action="store_true")
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("/tmp/small_boards"))
    a = ap.parse_args()
    eng, out = a.engine.resolve(), a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    cores = os.cpu_count() or 4
    env = {**os.environ, "GORGE_CARDS": str(eng / ".cards"), "ENGINE": str(eng), "GOMAXPROCS": "1"}
    subprocess.run(["go", "build", "-o", out / "payprobe", "./dirac/oracle/cmd/payprobe"], cwd=eng, check=True)
    parts = 24 if a.three else cores

    def run(cmd, stdout=None):
        r = subprocess.run([str(c) for c in cmd], cwd=eng, env=env, stdout=stdout or subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return r.returncode, "" if stdout else r.stdout, r.stderr

    def one(job):
        kind, i = job
        boards, res = out / f"{kind}{i}.json", out / f"{kind}{i}.jsonl"
        script = {"judge": "every_small_board.py", "land": "better_land_rule.py", "source": "extra_source_rule.py"}[kind]
        make = [boards, i, parts, *((3, 3) if a.three else (2,))] if kind == "judge" else ["make", i, parts, boards]
        rc, txt, err = run([sys.executable, HERE / script, *make])
        if rc:
            sys.exit(f"{script}: {err[-800:]}")
        with res.open("w") as fh:
            rc, _, err = run([out / "payprobe", boards], fh)
        if rc:
            sys.exit(f"payprobe on {boards}: {err[-800:]}")
        judge = [eng / "dirac/support/paycheck/paycheck.py"] if kind == "judge" else [HERE / script]
        rc, said, err = run([sys.executable, *judge, "judge", boards, res])
        if err:
            sys.exit(f"judging {boards}: {err[-800:]}")
        (out / f"{kind}{i}.txt").write_text(said)
        with res.open() as fh:
            stray = strays(map(json.loads, fh))
        return kind, int(txt.split()[-1]), said, stray

    jobs = [(k, i) for i in range(parts) for k in (("judge",) if a.three else ("judge", "land", "source"))]
    with cf.ThreadPoolExecutor(cores) as ex:
        got = list(ex.map(one, jobs))
    bad = False
    for kind in dict.fromkeys(k for k, _ in jobs):
        mine = [g for g in got if g[0] == kind]
        boards = sum(g[1] for g in mine)
        lost = sum(int(n) for g in mine for n in re.findall(r"^ *(\d+)  REFUSED$" if kind == "judge" else r"'errors': (\d+)", g[2], re.M))
        print(f"== {kind}: {boards} boards, {lost} of them could not be judged")
        stray = [x for g in mine for x in g[3]]
        if stray:
            print(f"  ILLEGAL: {len(stray)} plays offered of a card that isn't in the player's zones, first {stray[:5]}")
        bad |= bool(stray) or lost > (0 if kind == "judge" else boards / 100)
        for g in mine:
            if kind == "judge":  # its counts of what it judged are in the .txt file; print the faults
                print("\n".join(b.rstrip()[:1500] for b in re.split(r"\n(?=== )", g[2]) if re.match(FAULT, b)) or "  none")
            else:
                print("\n".join(ln[:600] for ln in g[2].splitlines() if not re.match(r"\d+ \('error'", ln)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
