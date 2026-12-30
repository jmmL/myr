#!/usr/bin/env python3
"""The final games before a training run: both engines on every population, each game accounted for.

    python3 dirac/support/finalgames/finalgames.py OUT --lists FOLDER --cards MH3.tsv --seed N [--real 10000] [--random 7500] [--odd 2500]
        [--net FILE --c1 3000] [--draft fdn]
        [--accept-legal-payments] [--part I/K] [--kfuzz BINARY]
    python3 dirac/support/finalgames/finalgames.py OUT --report [--final [--reviewed FILE]]

Run it at the root of the engine checkout to be tested, with GORGE_CARDS set and its card tables made. Populations:
  real    decks drawn from FOLDER/mh3.tsv.gz (a deck_lists.py list; fdn.tsv.gz with --draft fdn), random choices
  random  40-card two- and three-colour decks, 17 basic lands and 23 cards drawn from the names in --cards (random_deck), random choices
  odd     legal draft decks nobody would play, from the names in --cards (organic/boosters/MH3.tsv: every card a booster can hold):
          one to five colours, 40 to 100 cards, many copies of a card, hardly any lands or mostly lands (odd_deck), random choices
  c1      real decks that the real population didn't draw, with both seats' choices made by the network FILE (.orgw), no search
Every game is played with the bots' own menu checked against gorge (-surface bot) and each step held against the rules
(-steps). --part splits a run over machines: each plays its own share, into its own OUT, and --report takes all the OUTs.
A finished block of games is not played again, so a stopped run can be started again with the same arguments.

The report counts every game once: completed, stopped (a size limit or a gap in dirac; the cause), refused (a card, or a
pair of cards), differs (the engines or a check disagree), hang, error; and names the games to look at. It fails unless every
game asked for is there, both checks ran in every block of games, and none differs, hangs or ends in an error. Stopped
games are for a person to accept, up to 1 in 100; one refused game fails the run, since any legal draft deck must play. A report on
some of the parts says PARTIAL, never PASS.

Only --report --final calls a run finished. It also fails unless every part and all four populations are there with at least the
usual number of games (LEAST), every block holds exactly its own games, each with its own decks and seed and some turns and decisions, next to no
payment was left uncompared (MOST_CROWDED), and every stopped game is in the --reviewed file. The report prints the line that a stopped
game needs there, with the engine, the seed and the cause, for a person who has read the game to copy.

With --accept-legal-payments (kfuzz's switch of that name) a game passes when the engines pay for a play differently and gorge,
tapping by hand, makes the same play and reaches the same position. The report adds these payments up over the whole run, by
card and cause, those where dirac spent more than it had to apart, with the path of each saved game. More than 3 games and more
than 1 in 800 fails the run. (kfuzz holds each block to that limit too, so a block can end in exit 1 and the run still pass.)
A block's saved games are in OUT/<population>/repros/<its first game>/, the accepted ones in accepted/ there.
"""
import argparse, collections, csv, gzip, hashlib, json, os, pathlib, random, re, shutil, subprocess, sys

BLOCK = 250
# The largest share of a population that may be stopped; more fails the run. No game may be refused: any legal draft deck must play.
MOST_OPEN = {"stopped": 0.01, "refused": 0}
# How many games of the whole run may have an accepted payment, as kfuzz's maxAccepted: 20,000 random MH3 games had 8.
most_accepted = lambda games: max(3, games // 800)
OK, OPEN = ("completed",), ("stopped", "refused-card", "refused-pair")
KINDS = ("real", "random", "odd", "c1")
BASIC = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}
LEAST = {"real": 10000, "random": 7500, "odd": 2500, "c1": 3000}  # what a final run plays
MOST_CROWDED = 0.01  # the largest share of the payments and menus looked at that may be left uncompared in a final run
DRAFTED = 45  # the cards a player takes in a draft: three packs of 15


def colours(names, corpus):
    """name -> the colours of its mana cost, read from the card scripts; None for a land."""
    want, out = set(names), {}
    for f in pathlib.Path(corpus, "cardsfolder").rglob("*.txt"):
        text = f.read_text(encoding="utf-8").split("\nALTERNATE")[0]
        head = dict(ln.split(":", 1) for ln in text.splitlines() if ln.startswith(("Name:", "ManaCost:", "Types:")))
        if head.get("Name") in want: out[head["Name"]] = None if "Land" in head["Types"].split() else {c for c in head["ManaCost"] if c in BASIC}
    # a two-faced card's list name can hold both faces
    if want - set(out): raise SystemExit(f"no card script for {sorted(want - set(out))[:5]}")
    return out


def odd_deck(rng, cost):
    """A legal draft deck: at least 40 cards, at most DRAFTED of them drafted, any number of basic lands. It draws the number of
    colours, the size, the share of basic lands and the copies of one card each by itself, so the odd shapes also meet."""
    mine = set(rng.sample(sorted(BASIC), rng.randint(1, 5)))
    size = 40 if rng.random() < .5 else rng.randint(41, 100)
    basics = round(size * rng.choice([rng.uniform(0, .15), rng.uniform(.38, .45), rng.uniform(.6, .95)]))
    basics = max(basics, size - DRAFTED)
    fits = [n for n, c in cost.items() if n not in BASIC.values() and (c is None or c <= mine)]
    deck = collections.Counter()
    if rng.random() < .4: deck[rng.choice(fits)] = rng.randint(4, max(4, size - basics))
    while sum(deck.values()) < size - basics: deck[rng.choice(fits)] += 1
    for i in range(size - sum(deck.values())): deck[BASIC[sorted(mine)[i % len(mine)]]] += 1
    return deck


def made_decks(kind, seed, n, cost):
    """n decks of the population kind, "odd" or "random"."""
    rng, one = random.Random(f"{kind} {seed}"), {"odd": odd_deck, "random": random_deck}[kind]
    return [{"deck": f"{kind}_{i:05d}", "cards": "|".join(f"{c} {name}" for name, c in sorted(one(rng, cost).items()))} for i in range(n)]


def random_deck(rng, cost):
    """A 40-card draft deck of two or three colours: 17 basic lands and 23 of the cards that those colours can cast."""
    mine = set(rng.sample(sorted(BASIC), rng.choice((2, 3))))
    fits = [n for n, c in cost.items() if n not in BASIC.values() and (c is None or c <= mine)]
    deck = collections.Counter(rng.choice(fits) for _ in range(23))
    for i in range(17): deck[BASIC[sorted(mine)[i % len(mine)]]] += 1
    return deck


def deal(pick, out):
    """Writes the decks, two for each game, as kfuzz deck files."""
    (out / "decks").mkdir(parents=True, exist_ok=True)
    for r in pick:
        cards = [{"name": name, "count": int(c)} for c, name in (e.split(" ", 1) for e in r["cards"].split("|"))]
        (out / "decks" / f"{r['deck']}.json").write_text(json.dumps({"name": r["deck"], "cards": cards}))
    (out / "pairs.tsv").write_text("".join(f"{a['deck']}\t{b['deck']}\n" for a, b in zip(pick[::2], pick[1::2])))


def plan(a):
    """[(population, games, kfuzz arguments)]"""
    decks = lambda p: ["-kernel", "fdn", "-set", a.set, "-decks", str(a.out[0] / p / "decks"), "-pairs-file", str(a.out[0] / p / "pairs.tsv")]
    out = [("real", a.real, decks("real")), ("random", a.random, decks("random")), ("odd", a.odd, decks("odd"))]
    if a.net: out.append(("c1", a.c1, [*decks("c1"), "-net", a.net]))
    return [x for x in out if x[1]]


def part_of(text):
    """(i, k) of "i/k"."""
    m = re.fullmatch(r"(\d+)/(\d+)", text)
    if not m or not 1 <= int(m[1]) <= int(m[2]): raise SystemExit(f"part {text}: want I/K with I from 1 to K")
    return int(m[1]), int(m[2])


def play(a):
    out, (part, parts) = a.out[0], part_of(a.part)
    out.mkdir(parents=True, exist_ok=True)
    if "GORGE_CARDS" not in os.environ: raise SystemExit("set GORGE_CARDS to the card data (.cards)")
    git = lambda *x: subprocess.run(["git", *x], capture_output=True, text=True, check=True).stdout.strip()
    here = pathlib.Path(git("rev-parse", "--show-toplevel"))
    mine = [f":(top,exclude){out.resolve().relative_to(here)}"] if out.resolve().is_relative_to(here) else []
    if git("status", "--porcelain", "--", str(here), *mine): raise SystemExit("the checkout has changes that are not committed, so the run could not be named")
    kfuzz = a.kfuzz
    if not kfuzz:
        kfuzz = str((out / "kfuzz").resolve())
        subprocess.run(["go", "build", "-trimpath", *(["-tags", "netseats"] if a.net else []), "-o", kfuzz, "./dirac/oracle/cmd/kfuzz"], check=True)
    built = subprocess.run(["go", "version", "-m", kfuzz], capture_output=True, text=True, check=True).stdout
    commit = git("rev-parse", "HEAD")
    if f"vcs.revision={commit}" not in built or "vcs.modified=false" not in built: raise SystemExit(f"{kfuzz} was not built from {commit} as committed")
    digest = lambda p: hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()[:16]
    decks = pathlib.Path(a.lists) / f"{a.draft}.tsv.gz"
    me = {"engine": commit, "seed": a.seed, "set": a.set, "draft": a.draft, "real": a.real, "random": a.random, "odd": a.odd, "cards": digest(a.cards), "c1": a.c1 if a.net else 0,
          "decks": digest(decks), "net": digest(a.net) if a.net else None, "accept": a.accept_legal_payments, "part": a.part}
    f = out / "run.json"
    if f.exists() and json.loads(f.read_text()) != me: raise SystemExit(f"{out} holds another run: {f.read_text()}")
    f.write_text(json.dumps(me))
    rows = list(csv.DictReader(gzip.open(decks, "rt"), delimiter="\t"))
    need = {"real": 2 * a.real, "c1": 2 * me["c1"]}
    if len(rows) < sum(need.values()): raise SystemExit(f"the list holds {len(rows)} decks, {sum(need.values())} are needed")
    pick = random.Random(a.seed).sample(rows, sum(need.values()))
    pick = {"real": pick[:need["real"]], "c1": pick[need["real"]:]}
    names = [r["card"] for r in csv.DictReader(open(a.cards, encoding="utf-8"), delimiter="\t")]
    cost = colours(names, os.environ["GORGE_CARDS"])
    for p, n in (("odd", a.odd), ("random", a.random)): pick[p] = made_decks(p, a.seed, 2 * n, cost)
    for p, n, kernel in plan(a):
        if not (out / p / "pairs.tsv").exists(): deal(pick[p], out / p)
        (out / p).mkdir(exist_ok=True)
        for first in range(0, n, BLOCK):
            if first // BLOCK % parts != part - 1: continue
            done, part_file = out / p / f"games-{first:06d}.tsv", out / p / f"games-{first:06d}.part"
            if done.exists(): continue
            part_file.unlink(missing_ok=True)
            saved = out / p / "repros" / f"{first:06d}"
            if saved.exists(): shutil.rmtree(saved)  # of a try that was stopped; kfuzz adds to accepted-payments.jsonl
            size = min(BLOCK, n - first)
            cmd = [kfuzz, *kernel, "-surface", "bot", "-steps", "-mulligans", "1", "-seed", str(a.seed), "-first-pair", str(first), "-pairs", str(size), "-keep-going",
                   "-shrink", "0", "-workers", str(a.workers), "-game-timeout", "120s", "-games-out", str(part_file), "-out", str(saved), "-v", *(["-accept-legal-payments"] if a.accept_legal_payments else [])]
            log = out / p / f"games-{first:06d}.log"
            with open(log, "w") as g: rc = subprocess.run(cmd, stdout=g, stderr=subprocess.STDOUT).returncode
            got = part_file.read_text().count("\n") if part_file.exists() else 0
            print(f"{p} {first}: {got} of {size} games, exit {rc}", flush=True)
            if got == size: part_file.rename(done)


def pair_of(cause):
    m = re.match(r"interaction [^:]*: (.*?): ", cause)
    return m and m[1]  # card names hold commas, so the pair stays as kfuzz writes it


CHECKS = (  # a line kfuzz prints, what its numbers count, and which of them may not be 0
    (r"steps: (\d+) positions held against the rules; (\d+) copies .*?, (\d+) questions compared; (\d+) random lines",
     ("positions held against the rules", "copies played on", "questions on copies", "random lines on copies"), (0, 1, 2, 3)),
    (r"bot menu: (\d+) added plays, (\d+) other payments and (\d+) hand-tapped menus", ("added plays compared", "other payments compared", "hand-tapped menus compared"), (2,)))


def accepted_in(folder, log, games):
    """The payments accepted in a block and what is wrong with their list. Payments and games must be as many as kfuzz counted."""
    counted = re.findall(r"^accepted payments: (\d+) in (\d+) games", log, re.M)  # a line for each half of a run that a hang cut in two
    f = folder / "accepted-payments.jsonl"
    try: rows = [{**json.loads(ln), "folder": folder} for ln in f.read_text().splitlines()] if f.exists() else []
    except ValueError: return [], f"{f} is cut short"
    named = {r["pair"] for r in rows}
    if not counted: return rows, "accepted payments were not counted"
    n, in_games = (sum(map(int, x)) for x in zip(*counted))
    if (len(rows), len(named)) != (n, in_games) or not named <= set(games): return rows, f"{n} accepted payments in {in_games} games counted, {len(rows)} in {len(named)} saved"
    gone = [r["game"] for r in rows if not (folder / "accepted" / r["game"]).exists()]
    return rows, f"saved games are gone: {sorted(set(gone))}" if gone else ""


def show_accepted(rows, games):
    """Prints the run's accepted payments and returns whether there are too many."""
    of = lambda rows: len({(r["population"], r["pair"]) for r in rows})
    wasteful, n, most = [r for r in rows if r.get("waste")], of(rows), most_accepted(games)
    print(f"\naccepted payments: {len(rows)} in {n} of {games} games (at most {most}); {len(wasteful)} spent more than gorge's own")
    for title, some, why in (("as cheap as gorge's own", [r for r in rows if not r.get("waste")], "cause"), ("SPENT MORE than gorge's own", wasteful, "waste")):
        if not some: continue
        print(f"  {title}:")
        by = collections.defaultdict(list)
        for r in some: by[r["play"], r[why]].append(r)
        for (play, w), rs in sorted(by.items(), key=lambda x: (-len(x[1]), x[0])):
            print(f"    {len(rs):5d}  {play}: {w}  (in {of(rs)} games)")
            for path in dict.fromkeys(str(r["folder"] / "accepted" / r["game"]) for r in rs): print(f"           {path}")
    return n > most


def review_line(run, p, i, cause): return f"{run['engine'][:12]} {run['seed']} {p} {i} {cause}"


def report(outs, final=False, reviewed=None):
    runs = [json.loads((o / "run.json").read_text()) for o in outs]
    same = {json.dumps({k: v for k, v in r.items() if k != "part"}) for r in runs}
    if len(same) != 1: raise SystemExit(f"these are different runs: {same}")
    run = runs[0]
    have = [part_of(r["part"]) for r in runs]
    if len({k for _, k in have}) != 1 or len(set(have)) != len(have): raise SystemExit(f"these parts don't fit together: {have}")
    parts = have[0][1]
    print(f"engine {run['engine']}, seed {run['seed']}, card set {run['set']}, drafts of {run['draft']}, decks {run['decks']}, card list {run['cards']}, network {run['net']}")
    accept = run.get("accept", False)
    print(f"payments the engines choose differently: {'accepted when gorge proves them by hand' if accept else 'not accepted'}")
    bad, completed, accounted, accepted, read = [], 0, 0, [], {ln.strip() for ln in reviewed.read_text().splitlines()} if reviewed else set()
    if len(have) < parts:
        print(f"ONLY {len(have)} OF {parts} PARTS: what follows is about these alone")
        if final: bad.append(f"only {len(have)} of {parts} parts")
    for p in KINDS:
        if not run[p]:
            print(f"\n{p}: NOT ASKED FOR")
            if final: bad.append(f"{p}: not asked for")
            continue
        games, checks, crowded = {}, collections.Counter(), collections.Counter()
        if final and run[p] < LEAST[p]: bad.append(f"{p}: {run[p]} games asked for, a final run plays {LEAST[p]}")
        for o in outs:
            pairs = [ln.replace("\t", "|") for ln in (o / p / "pairs.tsv").read_text().splitlines()] if final and (o / p / "pairs.tsv").exists() else []
            for f in sorted((o / p).glob("games-*.tsv")):
                block = {}
                for ln in f.read_text().splitlines():
                    i, seed, decks, what, why, turns, decisions = ln.split("\t")
                    if int(i) in games or int(i) in block: raise SystemExit(f"{p} game {i} is there twice")
                    block[int(i)] = (what, why, decks, seed, int(turns), int(decisions))
                games.update(block)
                first = int(f.stem.removeprefix("games-"))
                if final and set(block) != set(range(first, min(first + BLOCK, run[p]))): bad.append(f"{p}, {f.stem}: not the games of this block")
                if final and any(g[2] != pairs[i] for i, g in block.items() if i < len(pairs)) or final and len(pairs) != run[p]: bad.append(f"{p}, {f.stem}: not the decks of its games")
                log = f.with_suffix(".log").read_text()
                if accept:
                    rows, wrong = accepted_in(o / p / "repros" / f.stem.removeprefix("games-"), log, block)
                    accepted += [{**r, "population": p} for r in rows]
                    if wrong: bad.append(f"{p}, {f.stem}: {wrong}")
                for n, play in re.findall(r"^bot menu not compared: (\d+) too many sources to try by hand: (.*)", log, re.M): crowded[play] += int(n)
                for line, names, needed in CHECKS:
                    # a run that a hang cut in two prints the line for each half
                    n = [sum(map(int, x)) for x in zip(*re.findall("^" + line, log, re.M))]
                    checks.update(dict(zip(names, n)))
                    if any(g[0] == "completed" for g in block.values()) and (not n or not all(n[k] for k in needed)): bad.append(f"{p}, {f.stem}: a check was off or saw nothing")
                    elif line.startswith("bot menu") and any(g[0] == "completed" for g in block.values()) and not n[0] + n[1]: bad.append(f"{p}, {f.stem}: no play was compared")
        asked = [i for i in range(run[p]) if i // BLOCK % parts + 1 in {k for k, _ in have}]
        missing = sorted(set(asked) - set(games))
        n = collections.Counter(g[0] for g in games.values())
        completed += n['completed']
        accounted += len(games)
        if final and len({g[3] for g in games.values()}) != len(games): bad.append(f"{p}: two games have one seed")
        empty = [i for i, g in games.items() if g[0] == "completed" and (g[4] < 1 or g[5] < 1)]
        if empty: bad.append(f"{p}: {len(empty)} completed games without a turn or a decision, first {empty[:5]}")
        looked = sum(v for k, v in checks.items() if k in CHECKS[1][1])
        if final and sum(crowded.values()) > MOST_CROWDED * looked: bad.append(f"{p}: {sum(crowded.values())} payments not compared, beside {looked} that were")
        finished = [g for g in games.values() if g[0] == "completed"]
        print(f"\n{p}: {len(asked)} games asked for, {len(games)} accounted for, {n['completed']} completed"
              + (f", {sum(g[4] for g in finished) / len(finished):.1f} turns and {sum(g[5] for g in finished) / len(finished):.0f} decisions each" if finished else ""))
        if missing: bad.append(f"{p}: {len(missing)} games not played, first {missing[:5]}")
        for kind, most in MOST_OPEN.items():
            still = sum(n[x] for x in OPEN if x.startswith(kind))
            if still > most * len(asked): bad.append(f"{p}: {still} games {kind}, more than {most:.0%}")
        if asked and not finished: bad.append(f"{p}: no game was completed")
        for k, v in checks.items(): print(f"  {v} {k}")
        print(f"  {sum(crowded.values())} payments NOT compared, too many sources" + (": " + ", ".join(f"{k} {v}" for k, v in crowded.most_common()) if crowded else ""))
        for what in sorted(set(n) - set(OK)):
            if what not in OPEN: bad.append(f"{p}: {n[what]} games: {what}")
            unread = [review_line(run, p, i, g[1]) for i, g in sorted(games.items()) if g[0] == what and what in OPEN and review_line(run, p, i, g[1]) not in read]
            if final and unread: bad.append(f"{p}: {len(unread)} games {what} that nobody has reviewed. For the --reviewed file, once read:\n    " + "\n    ".join(unread[:40]))
            print(f"  {what}: {n[what]}")
            by = collections.defaultdict(list)
            for i, g in sorted(games.items()):
                if g[0] == what: by[pair_of(g[1]) or g[1]].append(i)
            for why, ids in sorted(by.items(), key=lambda x: -len(x[1])): print(f"    {len(ids):5d}  {why[:200]}  (games {', '.join(map(str, ids[:4]))}{', ...' if len(ids) > 4 else ''})")
    if accept and show_accepted(accepted, accounted): bad.append("too many games with accepted payments: look for a fault that the proof lets through")
    if not completed: bad.append("no game was completed at all")
    print("\n" + ("FAIL\n  " + "\n  ".join(bad) if bad else "PASS: every part, every game and every check is there, and each stopped game is reviewed" if final else
                  ("PARTIAL, no fault in these parts" if len(have) < parts else "PASS") + ", once a person has accepted the stopped games" + (" and read the accepted payments" if accept else "") + " above; only --final calls the run finished"))
    return bool(bad)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", nargs="+", type=pathlib.Path)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--final", action="store_true", help="with --report: fail unless the whole run is there and each stopped game is reviewed")
    ap.add_argument("--reviewed", type=pathlib.Path, help="with --final: the stopped games that a person has read")
    ap.add_argument("--lists")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--real", type=int, default=10000)
    ap.add_argument("--random", type=int, default=7500)
    ap.add_argument("--odd", type=int, default=2500)
    ap.add_argument("--cards")
    ap.add_argument("--net")
    ap.add_argument("--c1", type=int, default=3000)
    ap.add_argument("--set", default="fdnblbmh3")
    ap.add_argument("--draft", choices=("mh3", "fdn"), default="mh3", help="the set whose draft decks are played")
    ap.add_argument("--accept-legal-payments", action="store_true", help="pass a payment that differs when gorge, tapping by hand, proves it; off: it fails the run")
    ap.add_argument("--part", default="1/1")
    ap.add_argument("--kfuzz")
    ap.add_argument("--workers", type=int, default=os.cpu_count())
    a = ap.parse_args()
    if a.final and not a.report or a.reviewed and not a.final: ap.error("--final goes with --report, and --reviewed with --final")
    if not a.report:
        if len(a.out) != 1 or not a.lists or not a.cards or a.seed is None: ap.error("a run needs one OUT, --lists, --cards and --seed")
        if (stem := pathlib.Path(a.cards).stem.lower()) in ("mh3", "fdn") and stem != a.draft: ap.error(f"--cards {a.cards} is not the list of --draft {a.draft}")
        play(a)
    sys.exit(report(a.out, a.final, a.reviewed))


if __name__ == "__main__": main()
