"""The two checks a new bot goes through before it replaces one (Neon's review of 27 Dec 2026, point 5.A5).

  gate.py cheap --bot organic/bots/B.json [--lists FOLDER] [--pairs 2000]
      Step 1, for every candidate. No search. On every set of organic/formats.json the candidate and today's champion play the
      raw ladder (ladder_sets.py), on the same deals against the same older networks, so the two are compared pair by pair.
      With --lists, also deck_lists.py check: every draftable card of every set still deals and is in training. Exits 1 if the
      candidate is worse beyond luck on any set (the whole 95% range below the champion), or the card check fails. It screens:
      passing it crowns nothing. Set the library as for any match (run_sets.sh gate).
      Also the blind-spot report (habits.py): what both do in the situations where strong players and our networks part, on the same
      positions. It is there to be read and fails nobody: a habit that moved the wrong way is worth a look, a match says what it costs.
      The engine's own rules and offer tests depend on the engine, not the bot: tools/engine_check.py, on an engine change.

  gate.py plan --bot organic/bots/B.json --name NAME --seed N [--target mh3,...] [--pairs 2000]
      Step 2, to promote: writes organic/matches/NAME.json, a match with search against the champions (then check, jobs, as
      for any match). With every set a target (the default) its rule is "average", the crown rule of 24 Dec 2026. A set left
      out of --target is "legacy", and the rule is "promote": better on the targets, and on the legacy sets taken together
      no worse by more than --max-loss-pooled points (none may be clearly worse on its own). With one or two legacy sets
      they play as many pairs as a target, with more of them half. It prints the chance that a bot 2 points better on the
      targets and level on the others passes, and writes no plan under 60% (--force).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import formats as F  # noqa: E402
import draw_decks
import match_sets as M  # noqa: E402

ROOT = F.ROOT
CURRENT = ROOT / "organic/bots/current.json"


def champions() -> dict[str, str]:
    """set -> the bot file of today's champion on it; a set without one is left out."""
    cur = json.loads(CURRENT.read_text())
    return {s: cur[f["champion"]]["file"] for s, f in F.FORMATS.items() if f.get("champion") in cur}


def playing() -> dict[str, str]:
    """The same, but with a champion's network widened to every card (match_sets.WIDENED), which the engines since 27 Dec 2026 need; older ones refuse it."""
    return {s: M.WIDENED.get(f, f) for s, f in champions().items()}


def compare(new: dict[str, list], old: dict[str, list]) -> dict:
    """new, old: anchor -> a score (or None) for each pair dealt. Over the anchors both played and the pairs both finished:
    the candidate's score less the champion's, one number a pair (its mean over the anchors), with its 95% range."""
    both = sorted(set(new) & set(old))
    if not both:
        return {"skipped": "no anchor that both bots played"}
    d = []
    for x in zip(*(new[a] for a in both), *(old[a] for a in both)):
        if None not in x:
            d.append((sum(x[:len(both)]) - sum(x[len(both):])) / len(both))
    if len(d) < 2:
        return {"skipped": "no pair that both bots finished"}
    mean = sum(d) / len(d)
    ci = 1.96 * (sum((v - mean) ** 2 for v in d) / (len(d) - 1) / len(d)) ** 0.5
    return {"anchors": both, "pairs": len(d), "gain": round(mean, 5), "ci95": round(ci, 5),
            "verdict": "worse" if mean + ci < 0 else "better" if mean - ci > 0 else "no difference shown"}


def ladder(bot: str, sets: list[str], pairs: int, folder: Path) -> dict[str, dict[str, list]]:
    """-> set -> anchor -> scores."""
    subprocess.run([sys.executable, str(ROOT / "organic/ladder_sets.py"), "run", "--bot", bot, "--sets", ",".join(sets),
                    "--pairs", str(pairs), "--out", str(folder)], check=True, cwd=ROOT)
    return {s: {a: json.loads((folder / f"{s}-{a}.json").read_text())["scores"]
                for a in F.FORMATS[s]["anchors"] if (folder / f"{s}-{a}.json").exists()} for s in sets}


def blind_spots(new: str, old: str, sets: list[str], runs: Path, out: Path) -> dict:
    """habits.py's report of the two bots' networks on positions from the champion's own games (made once a champion and library)."""
    net = {n: str(ROOT / json.loads(Path(b).read_text())["net"]) for n, b in (("candidate", new), ("champion", old))}
    tool, files = [sys.executable, str(ROOT / "organic/habits.py")], []
    for s in sets:
        f = runs / f"habits-{s}-{hashlib.sha256(Path(net['champion']).read_bytes() + (M.ROOT / M.open_list(s)).read_bytes()).hexdigest()[:12]}.npz"
        if not f.exists():
            drawn = runs / f"habits-decks-{s}"
            draw_decks.decks(M.ROOT / M.open_list(s), "held", 2000, 1, drawn)
            subprocess.run([*tool, "positions", str(f.with_name("new-" + f.name)), "--player", net["champion"], "--pool", str(drawn / "pool.tsv"), "--set", s], check=True, cwd=ROOT)
            f.with_name("new-" + f.name).replace(f)
        files.append(str(f))
    subprocess.run([*tool, "report", str(out), "--positions", *files, "--nets", *net.values(), "--names", *net], check=True, cwd=ROOT)
    return {"report": str(out), "moved the wrong way": json.loads(out.read_text())["moved the wrong way"]["champion"]}


def cheap(a) -> None:
    lib = Path(os.environ.get("ORGANIC_LIB", ""))
    if not lib.is_file():
        raise SystemExit("ORGANIC_LIB names no game library (run this through organic/run_sets.sh gate)")
    name = json.loads(Path(a.bot).read_text())["name"]
    out = ROOT / "organic/runs" / f"gate-{name}"
    # one folder of ladder results a library, so both bots' games are always from the same engine
    runs = ROOT / "organic/runs/gate-ladders" / hashlib.sha256(lib.read_bytes()).hexdigest()[:12]
    got: dict[str, dict] = {}
    spots: dict[str, dict] = {}

    def of(bot: str, sets: list[str]) -> dict:
        file = str((ROOT / bot) if not Path(bot).is_absolute() else Path(bot))
        return ladder(file, sets, a.pairs, runs / Path(bot).stem)

    champ = playing()
    mine = of(str(Path(a.bot).resolve()), list(F.SETS))
    for old in sorted(set(champ.values())):
        sets = [s for s in F.SETS if champ.get(s) == old]
        theirs = of(old, sets)
        for s in sets:
            got[s] = {"champion": old, **compare(mine[s], theirs[s])}
        out.mkdir(parents=True, exist_ok=True)
        try:
            spots[old] = blind_spots(a.bot, str(ROOT / old), sets, runs, out / f"habits-{Path(old).stem}.json")
        except (subprocess.CalledProcessError, OSError, KeyError) as x:   # information: the games above still count
            spots[old] = {"failed": repr(x)[:300]}
    for s in F.SETS:
        got.setdefault(s, {"skipped": "no champion on this set"})
    res = {"bot": name, "library": str(lib), "sets": got, "blind_spots": spots}
    if a.lists:
        res["cards"] = subprocess.run([sys.executable, str(ROOT / "organic/deck_lists.py"), "check", "--lists", a.lists], cwd=ROOT).returncode == 0
    res["passed"] = all(x.get("verdict") != "worse" and "skipped" not in x for x in got.values()) and res.get("cards", True)
    out.mkdir(parents=True, exist_ok=True)
    (out / "gate.json").write_text(json.dumps(res, indent=1))
    for s in F.SETS:
        x = got[s]
        print(f"{s.upper()}: " + (f"not compared: {x['skipped']}" if "skipped" in x else
                                  f"{100 * x['gain']:+.2f} +- {100 * x['ci95']:.2f} points against the champion ({x['pairs']} pairs): {x['verdict']}"))
    for old, x in spots.items():
        print(f"habits against {old}: " + (f"no report: {x['failed']}" if "failed" in x else "; ".join(x["moved the wrong way"]) or "none clearly moved the wrong way"))
    print("cards: " + ("not checked (no --lists)" if "cards" not in res else "all in" if res["cards"] else "FAILED"))
    print("cheap check: " + ("passed" if res["passed"] else "NOT passed"), flush=True)
    sys.exit(0 if res["passed"] else 1)


def plan(bot: str, targets: list[str], pairs: int, seed: int, max_loss_pooled: float, champ: dict[str, str]) -> dict:
    """One or two legacy sets alone say little, so they play every pair; more of them share the work."""
    if not targets or set(targets) - set(F.SETS) or set(champ) != set(F.SETS):
        raise SystemExit(f"--target is some of {list(F.SETS)}, and every set needs a champion in organic/bots/current.json")
    legacy = [s for s in F.SETS if s not in targets]
    looks = [[pairs // 2, 2.797], [pairs, 1.977]]
    sets = {}
    for i, s in enumerate(F.SETS):
        sets[s] = {"decks": "sealed" if F.FORMATS[s].get("sealed") else "open", "pairs": pairs // 2 if s in legacy and len(legacy) > 2 else pairs,
                   "seed": seed * 100 + i + 1}
        if legacy:
            sets[s]["role"] = "legacy" if s in legacy else "target"
    out = {"_doc": "Written by gate.py plan: the searched check before this bot replaces the champions.", "new": bot, "old": champ,
           "mode": "search", "sets": sets, "looks": looks, "rule": "promote" if legacy else "average", "max_loss": 1.5, "max_slower": 1.1}
    if legacy:
        out["max_loss_pooled"] = max_loss_pooled
    return out


def pass_chance(p: dict, gain: float = 2.0, n: int = 4000) -> float:
    """Of a win for a bot `gain` points better on the targets and level on the legacy sets."""
    full = {"max_loss_average": 0.0, **p, "sets": p["sets"]}
    return M.chance(full, {s: 0.0 if s in M.legacy_of(p) else gain for s in M.sets_of(p)}, p["rule"], n=n)[0]


def unplayable(s: str) -> int:
    """Sealed decks of a set that hold a card listed as one the engine can't play (not_in_training_yet.tsv)."""
    if "lists" not in F.FORMATS[s].get("sealed", {}):
        return 0
    import deck_lists
    import sealed_lists
    cant = {c for c, beside in deck_lists.allowed()[F.FORMATS[s]["code"]].items() if not beside}
    return sum(bool(cant & set(r["list"])) for r in sealed_lists.read(s))


def do_plan(a) -> None:
    path = ROOT / "organic/matches" / f"{a.name}.json"
    if path.exists():
        raise SystemExit(f"{path} exists: a plan is not rewritten")
    bot = str(Path(a.bot).resolve().relative_to(ROOT))
    targets = a.target.split(",") if a.target else list(F.SETS)
    p = plan(bot, targets, a.pairs, a.seed, a.max_loss_pooled, playing())
    chance = pass_chance({**p, "looks": [tuple(x) for x in p["looks"]]})
    print(f"a bot 2 points better on {', '.join(targets)} and level on the rest passes {chance:.0%} of the time")
    if chance < 0.6 and not a.force:
        raise SystemExit("too seldom to be worth the games: more --pairs or a wider --max-loss-pooled (or --force)")
    path.write_text(json.dumps(p, indent=1) + "\n")
    M.load(path)
    print(f"{path.relative_to(ROOT)}: written")
    for s in F.SETS:
        if n := unplayable(s):
            print(f"NOT YET PLAYABLE: {n} sealed {s} decks hold a card listed as unplayable; the match refuses to start until the engine plays them all")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=["cheap", "plan"])
    ap.add_argument("--bot", required=True)
    ap.add_argument("--lists", default="", help="cheap: the training lists to check every card against")
    ap.add_argument("--pairs", type=int, default=2000)
    ap.add_argument("--name", default="", help="plan: the match's name")
    ap.add_argument("--seed", type=int, default=0, help="plan: a new number, such as the experiment's")
    ap.add_argument("--target", default="", help="plan: the sets the candidate is meant to be better on (default: all)")
    ap.add_argument("--max-loss-pooled", type=float, default=1.5)
    ap.add_argument("--force", action="store_true", help="plan: write it though it would seldom pass")
    a = ap.parse_args()
    if a.step == "plan" and not (a.name and a.seed > 0):
        ap.error("plan needs --name and --seed")
    if a.step == "cheap":
        cheap(a)
    else:
        do_plan(a)


if __name__ == "__main__":
    main()
