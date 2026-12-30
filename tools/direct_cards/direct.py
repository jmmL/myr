#!/usr/bin/env python3
"""Play every card test on dirac alone, in the bot's exact settings: python3 tools/direct_cards/direct.py ENGINE [--breaks] [--update WHY]

ENGINE is a checkout of the engine branch with its card tables made (tools/engine_cards.py). About a minute the first time, then 15 s on 4 cores.
known.tsv lists every test that doesn't pass or has a note, with the reason and a mark of what it said. Anything else fails the run, a listed test that passes included.
--breaks also breaks the engine in each way that breaks.tsv lists, one at a time (15 s to a minute each), and says how many tests notice.
--update WHY rewrites known.tsv from this run: old reasons stay, new lines get WHY and need a reader.
Exit 0: as listed. 1: something else. 2: the run itself broke.
"""
import argparse
import collections
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
KNOWN = HERE / "known.tsv"
FOLDERS = ["mh3text/top", "mh3text/rest", "mh3text/older", "mh3text/pairs", "mh3text/edges", "mh3text/kicker", "fdntext", "fdntext/pairs",
           "direct_cards/tests"]  # the last: what only the bot's settings decide, and breaks no other test noticed
LAID = {"dirac_scen.go": "dirac/scen_direct.go", "rules_scen.go": "engine/rules/scen_direct.go", "adapter_scen.go": "dirac/adapter/scen_direct.go",
        "oracle_direct.go": "dirac/oracle/scen_direct.go", "directcards/main.go": "dirac/oracle/cmd/directcards/main.go"}
BOT_SWITCHES = {"all_options", "keep_hand"}  # c1's
ENGINE_SWITCHES = BOT_SWITCHES | {"solver", "sac_mana", "sac_treasure", "old_fees", "mulligans"}
SEARCH_SETTINGS = set("""cache_key128 look_ext look_ext_combat_cap look_ext_rule opp_belief panic_stop_frac playout playout_cap playout_depth playout_drop_z
    playout_look_k playout_look_tau playout_max_asks playout_stop_eq playout_stop_step playout_stop_z playout_tau playout_turns seen_worlds stall_skip
    unbiased_deal""".split())


class Broken(Exception):
    pass


def engine_settings(text):
    """The lines of organic/env.go that set the engine up: gameConfig whole, and every line that touches dcfg."""
    game = re.search(r"^func \(e \*Env\) gameConfig\(.*?^}", text, re.M | re.S)
    lines = [re.sub(r"\s*//.*", "", x).strip() for x in text.splitlines() if "e.dcfg" in x] + (game[0].splitlines() if game else ["no gameConfig"])
    return "\n".join(x for x in lines if x.strip()) + "\n"


def same_settings(engine, bot):
    """The runner copies the bot's settings (BotConfig in gotools/oracle_direct.go); stop when either source has moved on."""
    for name, s in bot["sets"].items():
        if new := set(s["settings"]) - ENGINE_SWITCHES - SEARCH_SETTINGS:
            raise Broken(f"the bot has settings for {name} that this runner doesn't know: {sorted(new)}. Do they change the engine?")
        on = {k for k in ENGINE_SWITCHES if s["settings"].get(k)}
        if on != BOT_SWITCHES:
            raise Broken(f"the bot plays {name} with {sorted(on)}, this runner with {sorted(BOT_SWITCHES)}: change BotConfig")
    if engine_settings((engine / "organic/env.go").read_text()) != (HERE / "env-settings.txt").read_text():
        raise Broken("organic/env.go sets the engine otherwise than when BotConfig was copied from it: compare with env-settings.txt, then change both")


def build(engine, out, swap=()):
    """Build the runner, with the engine files in swap ({file: other text}) replaced. Its files are laid over the checkout by the compiler; nothing is copied into it."""
    switches = sorted(set(re.findall(r"^(?:var|\t)\s*(Debug\w+)\s+bool\b", "\n".join(p.read_text() for p in (engine / "dirac").glob("*.go")
                                                                                       if not p.name.endswith("_test.go")), re.M)))
    gen = out / "breaks.go"
    gen.write_text('package oracle\n\nimport "github.com/adams-shaun/gorge/dirac"\n\n// DirectBreaks is dirac\'s own switches that break a rule.\n'
                   "var DirectBreaks = map[string]*bool{\n" + "".join(f'\t"{s}": &dirac.{s},\n' for s in switches) + "}\n")
    laid = {str(engine / dst): str(HERE / "gotools" / src) for src, dst in LAID.items()} | {str(engine / "dirac/oracle/scen_breaks.go"): str(gen)}
    if there := [d for d in laid if Path(d).exists()]:
        raise Broken(f"already in the checkout: {there}")
    for i, (name, text) in enumerate(dict(swap).items()):
        (out / f"swap{i}.go").write_text(text)
        laid[str(engine / name)] = str(out / f"swap{i}.go")
    (out / "overlay.json").write_text(json.dumps({"Replace": laid}))
    subprocess.run(["go", "build", "-buildvcs=false", "-overlay", str(out / "overlay.json"), "-o", str(out / "directcards"), "./dirac/oracle/cmd/directcards"],
                   cwd=engine, check=True)


def play(engine, exe, *flags, folders=FOLDERS):
    env = {**os.environ, "GORGE_CARDS": str(engine / ".cards")}
    p = subprocess.run([str(exe), "-workers", str(os.cpu_count()), *flags, *(f"{f}={TOOLS / f / 'scenarios'}" for f in folders)],
                       cwd=engine, env=env, capture_output=True, text=True)
    if p.returncode:
        raise Broken(p.stderr[-2000:])
    return {r["case"]: r for r in map(json.loads, p.stdout.splitlines())}


def count_tests():
    return sum(len(json.loads(p.read_text())["scenarios"]) for f in FOLDERS for p in (TOOLS / f / "scenarios").glob("*.json"))


def mark(r):
    """A short mark of what a test said, so that a listed test can't start to fail in another way, nor a passing one gain a note, unseen."""
    said = sorted(r.get("fails", []) + r.get("notes", []))  # the runner reads some expectations in no fixed order
    return hashlib.sha1("\n".join(said).encode()).hexdigest()[:8] if said else "-"


def read_known(text):
    return {c: (v, m, why) for c, v, m, why in (x.split("\t") for x in text.splitlines() if x and x[0] != "#")}


def judge(results, known):
    """What differs from the list: (not listed, listed with another outcome, listed but not played)."""
    odd = {c: (r["verdict"], mark(r)) for c, r in results.items() if r["verdict"] != "pass" or r.get("notes")}
    new = sorted(c for c in odd if c not in known)
    moved = sorted(c for c, k in known.items() if c in results and odd.get(c, ("pass", "-")) != k[:2])
    return new, moved, sorted(set(known) - set(results))


def break_engine(engine, results, tmp):
    """Break the engine each way of breaks.tsv: how many of the passing tests notice."""
    missed = []
    for what, where, *swap in (x.split("\t") for x in (HERE / "breaks.tsv").read_text().splitlines() if x[0] != "#"):
        flags, out = ["-break", where], tmp
        if swap:
            old, new = swap
            text = (engine / "dirac" / where).read_text()
            if old not in text:
                raise Broken(f"breaks.tsv: {where} no longer has: {old}")
            flags, out = [], tmp / "broken"
            out.mkdir(exist_ok=True)
            build(engine, out, {f"dirac/{where}": text.replace(old, new)})
        broken = play(engine, out / "directcards", *flags)
        n = sum(broken[c]["verdict"] != "pass" for c, r in results.items() if r["verdict"] == "pass")
        print(f"broken: {what}: {n} tests notice", flush=True)
        if not n:
            missed.append(what)
    print("nothing notices: " + ("; ".join(missed) or "none"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("engine", type=Path)
    ap.add_argument("--breaks", action="store_true")
    ap.add_argument("--update", metavar="WHY")
    a = ap.parse_args()
    engine = a.engine.resolve()
    same_settings(engine, json.loads((TOOLS.parent / "organic/bots/resolved/c1.json").read_text()))
    with tempfile.TemporaryDirectory() as tmp:
        build(engine, Path(tmp))
        exe = Path(tmp) / "directcards"
        results = play(engine, exe)
        if len(results) != count_tests():
            raise Broken(f"{len(results)} tests played of {count_tests()}")
        lies = play(engine, exe, folders=["direct_cards/wrong"])
        if not lies or (passed := [c for c, r in lies.items() if r["verdict"] == "pass"]):
            raise Broken(f"tests that expect something wrong pass: {passed}")
        print(", ".join(f"{n} {v}" for v, n in collections.Counter(r["verdict"] for r in results.values()).most_common())
              + f"; {sum('notes' in r for r in results.values())} with something this runner can't read or the bot isn't asked")
        text = KNOWN.read_text()
        known = read_known(text)
        if not a.update and f"# {len(results)} tests\n" not in text:
            raise Broken(f"{len(results)} tests played, {text.splitlines()[0][2:]} listed: if tests were added or taken away, use --update")
        if a.update:
            asked = play(engine, exe, "-trample-ask")
            out = [f"# {len(results)} tests", "# test\tverdict\tmark of what it said\twhy"]
            for c, r in sorted(results.items()):
                if r["verdict"] == "pass" and not r.get("notes"):
                    continue
                old = known.get(c, ("", "", ""))
                why = old[2] if old[0] == r["verdict"] and r["verdict"] != "pass" else reason(r, asked[c]) or f"{a.update} ({datetime.date.today()})"
                out.append(f"{c}\t{r['verdict']}\t{mark(r)}\t{why}")
            KNOWN.write_text("\n".join(out) + "\n")
            known = read_known(KNOWN.read_text())
        new, moved, gone = judge(results, known)
        for c in new:
            print(f"NEW    {c}: {said(results[c])}")
        for c in moved:
            print(f"MOVED  {c}: {said(results[c])}. Listed as {known[c][0]}: {known[c][2]}")
        for c in gone:
            print(f"GONE   {c}: listed, but there is no such test")
        if a.breaks:
            break_engine(engine, results, Path(tmp))
    return 1 if new or moved or gone else 0


def said(r):
    return f"{r['verdict']}: " + ("; ".join(r.get("fails", []) + r.get("notes", [])) or "nothing to say")[:400]


def reason(r, asked):
    """The reasons that are a class of tests, not one test."""
    if r["verdict"] == "pass":
        kinds = {"no card in this game reads": "type not kept", "payments are made": "payment not asked", "only because untapped lands": "land could pay",
                 "nothing to acknowledge": "nothing to acknowledge"}
        got = [next((k for w, k in kinds.items() if w in n), None) for n in r["notes"]]
        return None if None in got else "note: " + ", ".join(sorted(set(got)))
    f = r["fails"][0]
    if asked["verdict"] == "pass":
        return "the bot isn't asked how to divide trample damage"
    if "mana ability" in f:
        return "uses a mana ability on its own; the bot pays automatically and has no such play"
    for words, why in (("shield counter", "starts with a shield counter in a game with no card that makes one; the engine then reads none"),
                       ("coin_flips", "fixes a coin flip, which this runner can't"), ("format commander", "a Commander game"),
                       ("look at a card", "asks who may look at a card, which this runner can't read"), ("not lowered", "dirac refuses a helper card: " + f[:80])):
        if words in f:
            return why
    return None


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Broken, subprocess.CalledProcessError) as e:
        print(f"the run broke: {e}", file=sys.stderr)
        sys.exit(2)
