"""Sealed crown decks for a set whose decks come from 17Lands' tables (MH3): decks no self-play has trained on, kept for
crowning matches. Two limits: 158 of them were already in the held-out half of the lists of 25 Dec 2026, which some
for-information measurements play (exp 308, 339), and exp 283's network, taught on people's games before 27 Dec, may have
seen their drafts. Foundations' since 30 Dec 2026 are drawn the same way (organic/sealed/fdn-30dec.tsv), split at a 60% win rate too
(draw_held's cut); the earlier 500, marked in the old pool (sealed.py, exp 280), stay for matches packed with them.

MH3's decks since 30 Dec 2026 (organic/sealed/mh3-30dec.tsv, `draw`; 500, to be representative of the whole
format as drafted): held-out decks of the complete list, one a draft, every player, each main colour combination at its share.
organic/sealed/mh3.tsv is the earlier file, kept for matches packed with it. The same two limits hold for the new one: 167
of its drafts were in the held-out half of the lists of 25 Dec 2026, and exp 283's network may have seen any of them.

The file (organic/formats.json, "sealed": {"lists": ...}) holds the decks themselves, so it doesn't depend on any pool or
engine. It is chosen once and never rebuilt. A deck is eligible if its draft is held out by the hash that has split MH3
since exp 228 and was never in an old list (organic/boosters/closed_drafts.tsv), it has at least 40 cards, every card is one
the set's boosters can hold, and its list is not a training deck's. One deck a draft; the number for each main colour pair is
in proportion to the eligible decks; within a pair the order is a hash of the draft. Whether the engine can play a card is
not asked: every draftable card is to work. deck_lists.py keeps these drafts out of training and of the held-out decks.

  python organic/sealed_lists.py build --set mh3 --corpus DIR [--n 500]   once; DIR has 17Lands' tables (deck_lists.py fetch)
  python organic/sealed_lists.py draw --set mh3 --out FILE         500 held-out decks of the complete list; then name FILE in formats.json
  python organic/sealed_lists.py check --set mh3                          the file is whole and every card is draftable
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deck_lists as D  # noqa: E402
import formats as F  # noqa: E402

COLS = ("deck", "draft", "build", "colors", "main_colors", "size", "cards")


def path(s: str) -> Path:
    return F.ROOT / F.FORMATS[s]["sealed"]["lists"]


def read(s: str, file: Path | None = None) -> list[dict]:
    """The sealed decks, in the file's order (the order a match deals them by). Fails if the file was edited."""
    file = Path(file or path(s))
    if not file.exists():
        raise SystemExit(f"no sealed decks at {file} (python organic/sealed_lists.py build --set {s})")
    head, *body = file.read_text().splitlines()
    if json.loads(head[2:])["body_sha256"] != _sha(body):
        raise SystemExit(f"{file} doesn't match its sha256: it was edited")
    return [r | {"list": D.parse(r["cards"])} for r in F.table(file)]


def _sha(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def deck_files(s: str, folder: Path | None = None) -> list[Path]:
    """The sealed decks as deck files the engine loads, written on first use."""
    folder = Path(folder or F.ROOT / "organic/runs/sealed-decks" / s)
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for r in read(s):
        f, tmp = folder / f"{r['deck']}.json", folder / f"{r['deck']}.{os.getpid()}.tmp"
        D.write_deck(tmp, r["deck"], r["list"])
        tmp.replace(f)   # several processes of one match write the same files
        out.append(f)
    return out


def choose(decks: list[dict], n: int, draftable: set[str], closed: dict[str, str], trained: set[str], min_deck: int = 40) -> list[dict]:
    """decks: deck_lists.corpus()'s. trained: list_id of every training list."""
    one: dict[str, dict] = {}
    for d in sorted(decks, key=lambda d: (d["draft"], d["build"])):
        if (d["draft"] not in one and d["draft"] not in closed and D.held_out(d["draft"]) and d["main"]
                and sum(d["cards"].values()) >= min_deck and set(d["cards"]) <= draftable and D.list_id(d["cards"]) not in trained):
            one[d["draft"]] = d
    seen, groups = set(), {}
    for d in sorted(one.values(), key=lambda d: hashlib.sha256(f"sealed:{d['draft']}".encode()).hexdigest()):
        if D.list_id(d["cards"]) not in seen:
            seen.add(D.list_id(d["cards"]))
            groups.setdefault(d["main"], []).append(d)
    total = sum(map(len, groups.values()))
    if total < n:
        raise SystemExit(f"only {total} eligible decks, {n} wanted")
    quota = {g: n * len(v) / total for g, v in groups.items()}
    take = {g: int(q) for g, q in quota.items()}
    for g in sorted(quota, key=lambda g: (-(quota[g] - take[g]), g))[: n - sum(take.values())]:
        take[g] += 1
    return sorted((d for g, v in groups.items() for d in v[:take[g]]), key=lambda d: d["draft"])


def build(s: str, corpus: str, n: int, lists: str) -> None:
    out = path(s)
    if out.exists():
        raise SystemExit(f"{out} exists: the sealed set is chosen once and never rebuilt")
    code = F.FORMATS[s]["code"]
    decks = D.corpus(code, Path(corpus))
    trained = {D.list_id(r["list"]) for r in D.read_list(lists, code) if r["split"] == "train"}
    pick = choose(decks, n, set(D.booster(code)), D.closed_drafts(code), trained, F.FORMATS[s]["min_deck"])
    rows = []
    for d in pick:
        col = d["main"] + (f"+{d['splash']}" if d["splash"] else "")
        rows.append("\t".join((f"{code}_sealed_{d['draft'][:12]}b{d['build']}_{col.replace('+', 'p')}", d["draft"], str(d["build"]), col,
                               d["main"], str(sum(d["cards"].values())), D.canon(d["cards"]))))
    body = ["\t".join(COLS), *rows]
    if len({r.split("\t")[0] for r in rows}) != len(rows):
        raise SystemExit("two decks got the same name")
    head = {"set": code, "corpus": D.REV, "n": len(rows), "body_sha256": _sha(body)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("# " + json.dumps(head) + "\n" + "\n".join(body) + "\n")
    print(json.dumps(head))


def draw_held(decks: list[dict], n: int, trained: set[str], barred: set[str], cut: float | None = None) -> list[dict]:
    """decks: every deck of the format (the complete list, with "draft", "build", "main", "split", "list").
    n held-out decks drawn at random, one a draft, nothing filtered by player or card: each main colour combination gets its
    share of all drafts, and within it the order is a hash of the draft. Not a training or imagined list (trained), nor a
    draft of an earlier crown set (barred). cut (Foundations, formats.json train_wr): many drafts of players with a win rate
    this high were training decks before 25 Dec 2026, so their held-out decks are fewer than their share; each colour
    combination is then split at cut too, and each half gets its share of all drafts."""
    share: dict[str, float] = {}
    builds: dict[str, list[dict]] = {}
    for d in decks:
        builds.setdefault(d["draft"], []).append(d)
    def cell(d):
        return (d["main"], cut is not None and d.get("wr") not in (None, "", "?") and float(d["wr"]) >= cut)
    for v in builds.values():
        for d in v:
            share[cell(d)] = share.get(cell(d), 0) + 1 / len(v)
    groups: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for draft in sorted(builds, key=lambda x: hashlib.sha256(f"crown2:{x}".encode()).hexdigest()):
        if draft in barred or not D.held_out(draft):
            continue
        ok = [d for d in builds[draft] if d["split"] == "held" and D.list_id(d["list"]) not in trained]
        if ok:
            d = min(ok, key=lambda d: hashlib.sha256(f"crown2:{draft}:{d['build']}".encode()).hexdigest())
            if D.list_id(d["list"]) not in seen:
                seen.add(D.list_id(d["list"]))
                groups.setdefault(cell(d), []).append(d)
    quota = {g: n * v / len(builds) for g, v in share.items()}
    take = {g: int(q) for g, q in quota.items()}
    for g in sorted(quota, key=lambda g: (-(quota[g] - take[g]), g))[: n - sum(take.values())]:
        take[g] += 1
    if cut is not None:   # a rare combination may lack decks on one side of cut: the other side of the same colours stands in
        for g, k in list(take.items()):
            over = k - len(groups.get(g, []))
            if over > 0:
                take[g] -= over
                take[(g[0], not g[1])] = take.get((g[0], not g[1]), 0) + over
    short = {g: (k, len(groups.get(g, []))) for g, k in take.items() if len(groups.get(g, [])) < k}
    if short:
        raise SystemExit(f"too few held-out decks (colours: wanted, there are) {short}")
    return sorted((d for g, k in take.items() if k for d in groups[g][:k]), key=lambda d: d["draft"])


def draw(s: str, lists: str, n: int, out: Path) -> None:
    """A new crown set from the held-out decks of the complete list; no download needed."""
    if out.exists():
        raise SystemExit(f"{out} exists: a sealed set is chosen once and never rebuilt")
    code = F.FORMATS[s]["code"]
    rows = D.read_list(lists, code)
    every = [{"draft": r["draft"], "build": int(r["build"]), "main": r["main_colors"], "colors": r["colors"], "split": r["split"],
              "wr": r.get("wr"), "list": r["list"]} for r in rows]   # the build left out only the earlier crown drafts and repeats of a list
    spec = F.FORMATS[s].get("sealed", {})
    had = [f for f in [spec.get("lists"), *spec.get("retired", [])] if f and (F.ROOT / f).exists()]
    old = {r["draft"] for f in had for r in read(s, F.ROOT / f)}
    import imagined_lists
    trained = {D.list_id(r["list"]) for r in rows if r["split"] == "train"}
    trained |= {D.list_id(r["list"]) for r in imagined_lists.read(s)}
    pick = draw_held(every, n, trained, old, F.FORMATS[s].get("train_wr"))
    body = ["\t".join(COLS), *["\t".join((f"{code}_sealed_{d['draft'][:12]}b{d['build']}_{d['colors'].replace('+', 'p')}", d["draft"],
                                          str(d["build"]), d["colors"], d["main"], str(sum(d["list"].values())), D.canon(d["list"]))) for d in pick]]
    if len({r.split("\t")[0] for r in body}) != len(body):
        raise SystemExit("two decks got the same name")
    head = {"set": code, "drawn_from": D.read_report(lists, code)["sha256"], "n": len(pick), "body_sha256": _sha(body)}
    out.write_text("# " + json.dumps(head) + "\n" + "\n".join(body) + "\n")
    print(json.dumps(head))


def check(s: str) -> None:
    rows, code = read(s), F.FORMATS[s]["code"]
    draftable, closed = set(D.booster(code)), D.closed_drafts(code)
    if "drawn_from" in json.loads(path(s).read_text().splitlines()[0][2:]):
        closed = {}   # drawn from all held-out decks: the old held-out drafts are part of the format
    bad = [r["deck"] for r in rows if not (set(r["list"]) <= draftable and D.held_out(r["draft"]) and r["draft"] not in closed
                                           and sum(r["list"].values()) >= F.FORMATS[s]["min_deck"])]
    if bad or len({r["draft"] for r in rows}) != len(rows):
        raise SystemExit(f"sealed decks that break the rule: {bad[:10]}")
    print(f"{code}: {len(rows)} sealed decks, one a draft, every card draftable")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["build", "draw", "check"])
    ap.add_argument("--set", default="mh3", choices=[s for s in F.SETS if F.FORMATS[s].get("sealed")])
    ap.add_argument("--corpus", default="")
    ap.add_argument("--lists", default=str(D.CURRENT), help="the training lists no sealed deck may repeat")
    ap.add_argument("--n", type=int, default=500)
    ap.add_argument("--out", type=Path, help="draw: the new file")
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.set, a.corpus, a.n, a.lists)
    elif a.cmd == "draw":
        draw(a.set, a.lists, a.n, a.out)
    else:
        check(a.set)


if __name__ == "__main__":
    main()
