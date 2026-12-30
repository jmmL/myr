"""Training deck lists for Foundations (FDN) and MH3, and the check that every draftable card is in them.

Rules (25 Dec 2026): the pool is ALL best-of-one draft decks, players of every level, and ALL draftable cards of both
sets must be in training. Rerun `build` after every batch of new engine cards, then `check`; a training run may start only if
`check` passes.

  python organic/deck_lists.py fetch                                17Lands Premier Draft tables (about 180 MB) into --corpus
  python organic/deck_lists.py build --set MH3 --out data/decks/all   writes mh3.tsv.gz and mh3.report.json
  python organic/deck_lists.py check --lists data/decks/all           exit 1 names every card that is missing
  python organic/deck_lists.py compare --old A --new B                what a new build added and lost, and why (no engine)
  python organic/deck_lists.py lobby --lists data/decks/all --out play/decks-aline       Battlesphere's MH3 decks

`build` and `check` ask the game library itself (ORGANIC_LIB, GORGE_CARDS; ORGANIC_SET=fdnblbmh3 is set here), so use the library of
the run the decks are for: a card is playable if a deck of it and basic lands can be dealt. A deck is left out if it holds a card
that isn't, if the engine refuses it against itself, if it has under 40 cards, or if the same list is already there. <set>.left_out.tsv.gz
says why for each (lists built before 26 Dec 2026 have none). If `check` runs another library or other card tables than the build did, it
deals every deck against itself again, with the match-ups and decks that were refused before and the same random match-ups. Best of one is
17Lands' Premier Draft; their public files have no Quick Draft for these sets. Every other deck counts once.

The list, <set>.tsv.gz, one deck a line: deck (name), split, colors, main_colors, size, cards ("2 Forest|1 Llanowar Elves|..."), draft,
build, wr (the player's win-rate bucket, empty if unknown), old_eval (1: held out before 25 Dec 2026 too).
Split by draft, so two builds of one draft never land on both sides:
- held   no self-play network has trained on it (exp 283's network, taught on people's games, has seen most drafts): the old held-out drafts, and a tenth of the drafts that were never in an old list, by the hash that
         has split MH3 since exp 228. (Foundations' decks of 60%+ players all have an old split, DraftZero's, which stays.)
- train  the rest, without any list that is also a held-out or sealed deck.
A held-out list that is also an old training deck (5 in Foundations) is in neither.
Foundations' 500 sealed crown decks (exp 280) and their drafts are in neither.

`build --set BLB --all-decks` keeps every deck, playable or not, for a set whose cards are still being added: blb.all.tsv.gz, and
in its report the missing cards by the number of decks that hold them. No run may train on it, and draw_decks.py refuses it.
`check` and `compare` cover FDN and MH3 only: add BLB to them before any run trains on a BLB list.

organic/boosters/<SET>.tsv: the set's draftable cards, everything its play or draft boosters can hold plus basic lands, made by
organic/booster_lists.py. organic/boosters/not_in_training_yet.tsv: the cards the check lets pass. kind "unplayable": the engine
refuses the card; "refused": it plays, but no real deck with it does, because of cards like the one named in "beside". The list may only
shrink: the check fails on a card listed there that is in training, and on one whose reason is gone (rebuild the lists, then take it off). organic/boosters/closed_drafts.tsv: the old held-out and
the sealed drafts. A set whose sealed decks are a file of their own (organic/sealed_lists.py; MH3, 27 Dec 2026) has those
drafts left out of both halves too; a list built before then has them in its held-out half, which `check` says and lets pass.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOSTERS = ROOT / "organic/boosters"
CURRENT = ROOT / "organic/pools/bo1-dec27"   # the complete lists: every draftable card of FDN and MH3
OLD_OK = "OLD_DECKS"   # a run that repeats history names the incomplete list or pool it wants here (paths, split by os.pathsep)
REV = "766a56bb"
URL = f"https://huggingface.co/datasets/TrevorJS/17lands-corpus/resolve/{REV}/{{t}}/expansion={{s}}/event=PremierDraft/data.parquet"
BASICS = ("Plains", "Island", "Swamp", "Mountain", "Forest")
WR = 0.60
COLS = ("deck", "split", "colors", "main_colors", "size", "cards", "draft", "build", "wr", "old_eval")
LEFT = ("draft", "build", "split", "list", "why", "blockers", "cards")
CANT = "a card the engine can't play"
SELF = "refused against itself"
CHUNK = 128


def booster(s: str) -> dict[str, str]:
    """card -> rarity, for all a Play Booster of the set can hold."""
    with open(BOOSTERS / f"{s}.tsv") as f:
        return {r["card"]: r["rarity"] for r in csv.DictReader(f, delimiter="\t")}


def require_complete(code: str, have: set, source: Path) -> None:
    """Rule (30 Dec 2026): decks to play, train on or imagine come from lists that hold every draftable card."""
    missing = sorted(set(booster(code)) - set(have))
    if not missing:
        return
    named = [Path(p).resolve() for p in os.environ.get(OLD_OK, "").split(os.pathsep) if p]
    what = f"{source} lacks {len(missing)} of {code}'s draftable cards, such as {', '.join(missing[:3])}"
    if Path(source).resolve() in named:
        print(f"[decks] {what}; used because {OLD_OK} names it", file=sys.stderr, flush=True)
        return
    raise SystemExit(f"{what}. Use the complete lists in {CURRENT.relative_to(ROOT)} (organic/draw_decks.py makes a pool from one). "
                     f"Only to repeat an earlier run: {OLD_OK}={source}")


_POOLS_SEEN: set = set()


def check_pool(pool: Path) -> None:
    """Refuses the deck pools of before December 2026 (formats.json's "pool": draft-zero/data/gorge and gorge-mh3) when they lack
    draftable cards. Every other pool is drawn from a list, which draw_decks.py checks."""
    pool = Path(pool)
    code = {Path(f["pool"]).parent.name: f["code"] for f in formats().FORMATS.values()}.get(pool.resolve().parent.name)
    if pool.name != "pool.tsv" or not code or (str(pool.resolve()), os.environ.get(OLD_OK)) in _POOLS_SEEN:
        return
    have = set()
    for line in pool.read_text().splitlines()[1:]:
        deck = pool.parent / "decks" / f"{line.split(chr(9))[0]}.json"
        have.update(c["name"] for c in json.loads(deck.read_text())["cards"])
    require_complete(code, have, pool)
    _POOLS_SEEN.add((str(pool.resolve()), os.environ.get(OLD_OK)))


def allowed() -> dict[str, dict[str, str]]:
    """set -> card -> "" if the engine doesn't play it, or the card it is refused beside"""
    out = defaultdict(dict)
    with open(BOOSTERS / "not_in_training_yet.tsv") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if r["kind"] not in ("unplayable", "refused") or (r["kind"] == "refused") != bool(r["beside"]):
                raise SystemExit(f"not_in_training_yet.tsv: {r['card']} has the kind {r['kind']!r} and beside {r['beside']!r}")
            out[r["set"]][r["card"]] = r["beside"]
    return out


def held_out(draft: str) -> bool:
    return int(hashlib.sha256(draft.encode()).hexdigest(), 16) % 10 == 0


def refused(paths: list[Path], pairs: list[tuple[int, int]]) -> set[int]:
    """Which match-ups (indexes into paths) the engine won't set up. Nothing is played."""
    os.environ["ORGANIC_SET"] = "fdnblbmh3"
    sys.path.insert(0, str(ROOT / "organic"))
    from env import OPP_SELF, Env
    bad = set()
    for lo in range(0, len(pairs), CHUNK):
        part = pairs[lo:lo + CHUNK]
        used = sorted({i for p in part for i in p})
        at = {i: k for k, i in enumerate(used)}
        env = Env([paths[i] for i in used], batch=len(part), opp=OPP_SELF, mulligans=2,
                  deals=[(at[a], at[b], lo + k + 1, 0) for k, (a, b) in enumerate(part)])
        obs = env.reset()
        ok = {int(d) for d in obs["deal"][obs["active"] > 0]} | {int(d) for d in obs["end_deal"][obs["end_game"] >= 0]}
        bad |= {lo + k for k in range(len(part)) if k not in ok}
        env.close()
    return bad


def write_deck(path: Path, name: str, cards: dict[str, int], note: str = "") -> None:
    path.write_text(json.dumps({"name": name, "format": "limited", "notes": note,
                                "cards": [{"name": n, "count": k} for n, k in sorted(cards.items())]}))


def canon(cards: dict[str, int]) -> str:
    return "|".join(f"{k} {n}" for n, k in sorted(cards.items()))


def parse(cards: str) -> dict[str, int]:
    return {n: int(k) for k, n in (x.split(" ", 1) for x in cards.split("|"))}


def list_id(cards: dict[str, int]) -> str:
    return hashlib.sha256(canon(cards).encode()).hexdigest()[:16]


def write_gz(path: Path, cols: tuple, rows: list[tuple]) -> None:
    with open(path, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0, filename="") as z:  # the same bytes every time
        z.write(("\n".join("\t".join(r) for r in [cols, *rows]) + "\n").encode())


def read_gz(path: Path) -> list[dict]:
    with gzip.open(path, "rt") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def pairs_play(pairs: dict[str, str], tmp: Path) -> set[str]:
    """The cards of pairs that the engine now deals in one deck with the card they were refused beside."""
    tmp.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, (a, b) in enumerate(pairs.items()):
        paths.append(tmp / f"{i}.json")
        write_deck(paths[-1], a, {**{x: 8 for x in BASICS}, a: 1, b: 1})
    bad = refused(paths, [(i, i) for i in range(len(paths))])
    shutil.rmtree(tmp)
    return {a for i, a in enumerate(pairs) if i not in bad}


def playable(cards: list[str], tmp: Path) -> set[str]:
    """The cards the engine plays: each is dealt in a deck of one copy and basic lands."""
    tmp.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, n in enumerate(cards):
        cards_ = Counter({b: 8 for b in BASICS})
        cards_[n] += 1
        paths.append(tmp / f"{i}.json")
        write_deck(paths[-1], n, cards_)
    bad = refused(paths, [(i, i) for i in range(len(paths))])  # an unknown name is refused too; a broken set-up raises
    good = {c for i, c in enumerate(cards) if i not in bad}
    shutil.rmtree(tmp)
    if not set(BASICS) <= good:
        raise SystemExit("the engine refuses basic lands: wrong library or card tables (ORGANIC_LIB, GORGE_CARDS)")
    return good


def corpus(s: str, folder: Path) -> list[dict]:
    """Every deck of the set's Premier Drafts: draft, build, time, colours, the player's win rate, cards."""
    import duckdb
    c = duckdb.connect()
    g, k = (str(folder / f"{s}.{t}.parquet") for t in ("games", "game_cards"))
    cards = defaultdict(dict)
    for d, b, n, x in c.execute("select draft_id, build_index, card, max(deck) from read_parquet(?) where deck > 0 group by 1, 2, 3", [k]).fetchall():
        cards[d, b][n.split(" // ")[0]] = int(x)
    out = [{"draft": d, "build": b, "time": str(t), "main": m or "", "splash": sp or "", "wr": w, "cards": cards[d, b]}
           for d, b, t, m, sp, w in c.execute("select draft_id, build_index, min(draft_time), min(main_colors), min(splash_colors), "
                                              "min(user_game_win_rate_bucket) from read_parquet(?) group by 1, 2", [g]).fetchall() if (d, b) in cards]
    return sorted(out, key=lambda d: (d["time"], d["draft"], d["build"]))


def closed_drafts(s: str) -> dict[str, str]:
    """draft -> "eval" or "sealed": drafts of the old held-out decks."""
    with open(BOOSTERS / "closed_drafts.tsv") as f:
        return {r["draft"]: r["why"] for r in csv.DictReader(f, delimiter="\t") if r["set"] == s}


def formats():
    """organic/formats.py, imported only where lists are built or checked: card_rows.py takes this file into packages without it."""
    sys.path.insert(0, str(ROOT / "organic"))
    import formats as F
    return F


def sealed_files(s: str) -> list[Path]:
    """The set's crown files, the one in use first, then the retired ones (formats.json)."""
    F = formats()
    spec = F.by_code(s).get("sealed", {})
    return [F.ROOT / p for p in [spec["lists"], *spec.get("retired", [])]] if "lists" in spec else []


def sealed_drafts(s: str) -> tuple[dict[str, str], str]:
    """draft -> "sealed" for a set whose sealed decks are their own files (organic/sealed_lists.py), retired ones too, and the
    sha256 of the file in use."""
    files = sealed_files(s)
    if not files:
        return {}, ""
    import sealed_lists
    return ({r["draft"]: "sealed" for f in files for r in sealed_lists.read(s.lower(), f)},
            hashlib.sha256(files[0].read_bytes()).hexdigest())


def old_train_wr(s: str) -> float:
    """Decks of players this good were training decks in the old lists (FDN); 2 (nobody) for a set without such a list."""
    return formats().by_code(s).get("train_wr", 2)


def split_of(s: str, d: dict, closed: dict[str, str]) -> str:
    if d["draft"] in closed:
        return "held" if closed[d["draft"]] == "eval" else "sealed"
    if (d["wr"] or 0) >= old_train_wr(s):
        return "train"  # DraftZero's split put it there: networks have trained on it
    return "held" if held_out(d["draft"]) else "train"


def read_list(folder: str, s: str, any_cards: bool = False) -> list[dict]:
    """any_cards: for tools that only look at a list (check, compare), never to play or train on it."""
    path = Path(folder) / f"{s.lower()}.tsv.gz"
    rows = read_gz(path)
    for r in rows:
        r["list"] = parse(r["cards"])
    if not any_cards and s in ("FDN", "MH3"):
        require_complete(s, {c for r in rows for c in r["list"]}, path)
    return rows


def read_report(folder: str, s: str) -> dict:
    return json.loads((Path(folder) / f"{s.lower()}.report.json").read_text())


def read_left(folder: str, s: str, rep: dict) -> list[dict] | None:
    """The decks the build left out, or None for a list built before they were recorded."""
    if "left_out_sha256" not in rep:
        return None
    path = Path(folder) / f"{s.lower()}.left_out.tsv.gz"
    if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != rep["left_out_sha256"]:
        raise SystemExit(f"{path} is missing or isn't the one its report describes")
    return read_gz(path)


def counts(decks: list[dict[str, int]]) -> tuple[Counter, Counter]:
    """card -> decks that hold it, card -> copies"""
    have, copies = Counter(), Counter()
    for d in decks:
        have.update(d.keys())
        copies.update(d)
    return have, copies


def per_rarity(copies: Counter, n: int, rarity: dict[str, str]) -> dict[str, float]:
    out = Counter()
    for c, k in copies.items():
        out[rarity[c]] += k
    return {r: round(out[r] / max(n, 1), 3) for r in ("common", "uncommon", "rare", "mythic")}


def refused_alone(decks: list[dict], tmp: Path) -> set[int]:
    """Indexes of the decks the engine won't deal against themselves. One process a core, a few thousand files at a time."""
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context
    step = 4096
    with ProcessPoolExecutor(int(os.environ.get("CORES", os.cpu_count() or 1)), mp_context=get_context("spawn")) as ex:
        jobs = [(lo, ex.submit(_alone, [d["cards"] for d in decks[lo:lo + step]], str(tmp / str(lo)))) for lo in range(0, len(decks), step)]
        return {lo + i for lo, j in jobs for i in j.result()}


def _alone(lists: list[dict], tmp: str) -> set[int]:
    folder = Path(tmp)
    folder.mkdir(parents=True)
    paths = [folder / f"{i}.json" for i in range(len(lists))]
    for p, cards in zip(paths, lists):
        write_deck(p, p.stem, cards)
    bad = refused(paths, [(i, i) for i in range(len(paths))])
    shutil.rmtree(folder)
    return bad


def pairs_refused(lists: list[dict], n: int, tmp: Path) -> list[list[str]]:
    """The match-ups, of n random ones, that the engine refuses."""
    rng = random.Random(1)
    use = rng.sample(lists, min(4000, len(lists)))
    pairs = [(rng.randrange(len(use)), rng.randrange(len(use))) for _ in range(n)]
    bad = match_ups(use, pairs, tmp)
    return sorted({tuple(sorted((canon(use[a]), canon(use[b])))) for k, (a, b) in enumerate(pairs) if k in bad})


def match_ups(lists: list[dict], pairs: list[tuple[int, int]], tmp: Path) -> set[int]:
    """Which of these match-ups between the lists the engine refuses."""
    tmp.mkdir(parents=True)
    paths = [tmp / f"{i}.json" for i in range(len(lists))]
    for p, cards in zip(paths, lists):
        write_deck(p, p.stem, cards)
    bad = refused(paths, pairs)
    shutil.rmtree(tmp)
    return bad


def build(o) -> None:
    s, out = o.set, Path(o.out)
    stem = s.lower() + (".all" if o.all_decks else "")  # a list with unplayable decks mustn't pass for a training list
    target, partial = out / f"{stem}.tsv.gz", out / f"{stem}.partial"
    if target.exists():
        raise SystemExit(f"{target} exists: choose a new folder, runs may be reading this one")
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="deck-lists-"))
    rarity, closed = booster(s), closed_drafts(s)
    min_deck = formats().by_code(s).get("min_deck", 40)
    sealed, sealed_sha = sealed_drafts(s)
    ok = playable(sorted(rarity), tmp / "probe")
    decks = corpus(s, Path(o.corpus))
    odd = {c for d in decks for c in d["cards"]} - set(rarity)
    if odd:
        raise SystemExit(f"{s}: decks hold cards that organic/boosters/{s}.tsv lacks: {sorted(odd)}")
    for d in decks:
        d["split"] = split_of(s, d, {**closed, **sealed})
    trained = {frozenset(d["cards"].items()) for d in decks if d["split"] == "train" and (d["wr"] or 0) >= old_train_wr(s)}
    spoilt = {frozenset(d["cards"].items()) for d in decks if d["split"] == "held"} & trained
    # exact duplicates: a held-out or sealed copy counts first, so its list can't be trained on
    seen, keep, left = set(), [], []
    for d in sorted(decks, key=lambda d: ("sealed", "held", "train").index(d["split"])):
        same = frozenset(d["cards"].items())
        why = ("sealed" if d["split"] == "sealed" else f"under {min_deck} cards" if sum(d["cards"].values()) < min_deck else
               "held-out list that is an old training deck" if same in spoilt else
               CANT if not o.all_decks and not set(d["cards"]) <= ok else "same list twice" if same in seen else "")
        seen.add(same)
        if why:
            left.append((d, why))
        else:
            keep.append(d)
    can = [i for i, d in enumerate(keep) if set(d["cards"]) <= ok]  # all of them, without --all-decks
    bad = {can[i] for i in refused_alone([keep[i] for i in can], tmp)}
    worse = set() if o.all_decks else {canon(keep[i]["cards"]) for i in bad}
    left = [(d, SELF if why == "same list twice" and canon(d["cards"]) in worse else why) for d, why in left]
    if not o.all_decks:
        left += [(keep[i], SELF) for i in sorted(bad)]
    lost = Counter(why for _, why in left)
    lost.setdefault(SELF, 0)
    for i, d in enumerate(keep):
        d["refused"] = i in bad  # still in the list with --all-decks
    keep = sorted((d for d in keep if o.all_decks or not d["refused"]), key=lambda d: (d["time"], d["draft"], d["build"]))
    rows = []
    for d in keep:
        col = d["main"] + (f"+{d['splash']}" if d["splash"] else "")
        d["name"] = f"{s}_all_{d['draft'][:12]}b{d['build']}_{(col or 'C').replace('+', 'p')}"
        rows.append((d["name"], d["split"], col, d["main"], str(sum(d["cards"].values())), canon(d["cards"]), d["draft"], str(d["build"]),
                     "" if d["wr"] is None else f"{d['wr']:.2f}", str(int(d["draft"] in closed))))
    if len({d["name"] for d in keep}) != len(keep):
        raise SystemExit("two decks got the same name")
    write_gz(partial, COLS, rows)
    left_file = out / f"{stem}.left_out.tsv.gz"
    write_gz(left_file, LEFT, [(d["draft"], str(d["build"]), d["split"], list_id(d["cards"]), why,
                                "|".join(sorted(set(d["cards"]) - ok)), canon(d["cards"]) if why == SELF else "")
                               for d, why in sorted(left, key=lambda x: (x[0]["time"], x[0]["draft"], x[0]["build"]))])

    def look(ds: list[dict]) -> dict:
        lists = [d["cards"] for d in ds]
        have, copies = counts(lists)
        level = Counter("unknown" if d["wr"] is None else "60%+" if d["wr"] >= WR else "55-60%" if d["wr"] >= 0.55 else "50-55%" if d["wr"] >= 0.5
                        else "under 50%" for d in ds)
        return {"decks": len(ds), "drafts": len({d["draft"] for d in ds}), "copies_a_deck": per_rarity(copies, len(ds), rarity),
                "players_win_rate": {k: round(v / len(ds), 3) for k, v in sorted(level.items())},
                "colours": {k or "none": round(v / len(ds), 3) for k, v in Counter(d["main"] for d in ds).most_common(12)},
                "mean_size": round(sum(sum(x.values()) for x in lists) / len(ds), 2), "have": have}

    train, held, real = (look(x) for x in ([d for d in keep if d["split"] == "train"], [d for d in keep if d["split"] == "held"], decks))
    th, rh = train.pop("have"), real.pop("have")
    held.pop("have")
    crossed = pairs_refused([d["cards"] for d in keep if d["split"] == "train" and set(d["cards"]) <= ok and not d["refused"]], o.cross, tmp / "x")
    rep = {"set": s, "corpus": REV, "sha256": hashlib.sha256(partial.read_bytes()).hexdigest(), **engine(),
           "left_out": dict(lost), "train": train, "held": held, "all_decks_in_17lands": real, "booster_cards": len(rarity), "playable": len(ok),
           "not_playable": sorted(set(rarity) - ok), "playable_but_in_no_training_deck": sorted(c for c in ok if not th[c]),
           "fewest_training_decks": sorted(((th[c], c) for c in ok), key=lambda x: x)[:12],
           "under_half_as_often_as_real": sorted(c for c in ok if th[c] / train["decks"] < 0.5 * rh[c] / real["decks"]),
           "random_match_ups": o.cross, "random_match_ups_refused": len(crossed), "refused_pairs": crossed,
           "left_out_sha256": hashlib.sha256(left_file.read_bytes()).hexdigest(), "allowed": allowed()[s], **({"sealed_sha256": sealed_sha} if sealed else {})}
    if o.all_decks:
        missing = sorted(set(rarity) - ok)
        rep["playable_today"] = {x: sum(set(d["cards"]) <= ok and not d["refused"] for d in keep if d["split"] == x) for x in ("train", "held")}
        rep["refused_against_itself"] = len(bad)  # every card works alone; in the list, not in playable_today
        rep["missing_cards"] = sorted(
            ({"card": c, "rarity": rarity[c], "decks": sum(c in d["cards"] for d in keep),
              "only_blocker_in": sum(set(d["cards"]) - ok == {c} for d in keep)} for c in missing), key=lambda x: (-x["decks"], x["card"]))
    shutil.rmtree(tmp)
    (out / f"{stem}.report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False) + "\n")
    partial.rename(target)
    print(json.dumps(rep, indent=1, ensure_ascii=False))


def engine() -> dict[str, str]:
    """Which game library and card tables answered."""
    tables = sorted(Path(os.environ["GORGE_CARDS"]).glob("kernel-tables/*/fdnblbmh3.ktab"))
    return {"library_sha256": hashlib.sha256(Path(os.environ["ORGANIC_LIB"]).read_bytes()).hexdigest(),
            "card_tables_sha256": ",".join(hashlib.sha256(p.read_bytes()).hexdigest() for p in tables)}


def problems(s: str, rarity: dict[str, str], ok: set[str], have: Counter, allow: dict[str, str], least: int,
             freed: set[str] = frozenset()) -> list[str]:
    """What breaks the rule that every draftable card is in training."""
    out = []
    for c in sorted(set(rarity) - set(BASICS)):
        if c not in allow and c not in ok:
            out.append(f"{s}: {c} ({rarity[c]}) can't be played by this engine")
        elif c not in allow and have[c] < least:
            out.append(f"{s}: {c} ({rarity[c]}) is in {have[c]} training decks, at least {least} wanted")
        elif c in allow and have[c] >= least:
            out.append(f"{s}: {c} is on the allowed list but is in {have[c]} training decks: take it off")
        elif c in allow and (c in freed if allow[c] else c in ok):
            out.append(f"{s}: {c} is playable now but in {have[c]} training decks: rebuild the list, then take it off the allowed list")
    return out + [f"{s}: {c} is on the allowed list but not in the boosters" for c in sorted(set(allow) - set(rarity))]


def split_problems(s: str, rows: list[dict], closed: dict[str, str], ok: set[str]) -> list[str]:
    """What breaks the split, or a deck the engine can't play, in either half."""
    by = {x: [r for r in rows if r["split"] == x] for x in ("train", "held")}
    out = [f"{s}: {r['deck']} has the split {r['split']!r}" for r in rows if r["split"] not in by]
    out += [f"{s}: {r['deck']} is a training deck from a held-out draft" for r in by["train"] if r["draft"] in closed]
    out += [f"{s}: {r['deck']} is a sealed deck" for r in by["held"] if closed.get(r["draft"]) == "sealed"]
    out += [f"{s}: draft {d} is in both halves" for d in sorted({r["draft"] for r in by["train"]} & {r["draft"] for r in by["held"]})]
    lists = Counter(frozenset(r["list"].items()) for r in rows)
    out += [f"{s}: {r['deck']} has a list that is there twice" for r in rows if lists[frozenset(r["list"].items())] > 1]
    out += [f"{s}: {r['deck']} holds {c}, which the engine can't play" for r in rows for c in sorted(set(r["list"]) - ok)]
    return out


def sealed_check(s: str, rows: list[dict], rep: dict) -> tuple[dict[str, str], list[str], str]:
    """For split_problems: the closed drafts to hold this list to; what else is wrong; a note to print."""
    closed = closed_drafts(s)
    sealed, sha = sealed_drafts(s)
    if not sealed:
        return closed, [], ""
    if rep.get("sealed_sha256") == sha:
        return {**closed, **sealed}, [], ""
    if "sealed_sha256" in rep:
        import sealed_lists
        had = next((f for f in sealed_files(s)[1:] if hashlib.sha256(f.read_bytes()).hexdigest() == rep["sealed_sha256"]), None)
        if not had:
            return {**closed, **sealed}, [f"{s}: the list was built with another file of sealed decks"], ""
        built = {r["draft"]: "sealed" for r in sealed_lists.read(s.lower(), had)}
        closed, sealed = {**closed, **built}, {d: v for d, v in sealed.items() if d not in built}
    # built before these sealed decks were chosen: they may be among its held-out decks, never among its training decks
    bad = [f"{s}: {r['deck']} is a training deck from a sealed deck's draft" for r in rows if r["split"] == "train" and r["draft"] in sealed]
    n = sum(r["split"] == "held" and r["draft"] in sealed for r in rows)
    return closed, bad, f"{s}: note: this list is older than the sealed decks and holds {n} of their drafts as held out; rebuild it before judging on them"


def conflicts(card: str, partners: list[str], tmp: Path) -> list[str]:
    """The partners the engine won't deal in one deck with the card."""
    decks = [{**{x: 8 for x in BASICS}, card: 1, p: 1} for p in partners]
    return [partners[i] for i in sorted(match_ups(decks, [(i, i) for i in range(len(decks))], tmp))]


def retest(s: str, rep: dict, rows: list[dict], left: list[dict] | None, tmp: Path) -> list[str]:
    """For another build than the list's: deal its decks and match-ups again. Known refusals are only reported."""
    bad = refused_alone([{"cards": r["list"]} for r in rows], tmp / "self")
    out = [f"{s}: {rows[i]['deck']} is refused against itself" for i in sorted(bad)]
    before = [parse(c) for c in sorted({r["cards"] for r in left or [] if r["why"] == SELF})]
    if before:
        now = len(match_ups(before, [(i, i) for i in range(len(before))], tmp / "before"))
        print(f"{s}: {len(before)} lists were refused against themselves: {now} still are, {len(before) - now} play now")
    known = {tuple(sorted(p)) for p in rep.get("refused_pairs", [])}
    if known:
        lists = sorted({c for p in known for c in p})
        still = match_ups([parse(c) for c in lists], [(lists.index(a), lists.index(b)) for a, b in sorted(known)], tmp / "known")
        print(f"{s}: {len(known)} match-ups were refused before: {len(still)} still are, {len(known) - len(still)} play now")
    train = [r["list"] for r in rows if r["split"] == "train"]
    new = [p for p in pairs_refused(train, rep["random_match_ups"], tmp / "cross") if p not in known]
    count = rep.get("random_match_ups_refused", 0)
    if new and count and "refused_pairs" not in rep:
        # a list built before 26 Dec 2026 kept only how many were refused, so which of these are new can't be told
        print(f"{s}: {len(new)} random match-ups are refused; the build counted {count} and didn't keep which")
        if len(new) <= count:
            new = []
    return out + [f"{s}: a match-up is now refused: {a} AGAINST {b}" for a, b in new]


def check(o) -> None:
    allow, bad = allowed(), []
    F = formats()
    for s in (F.FORMATS[k]["code"] for k in F.SETS):
        rarity = booster(s)
        tmp = Path(tempfile.mkdtemp(prefix="deck-lists-"))
        ok = playable(sorted(rarity), tmp / "probe")
        freed = pairs_play({c: b for c, b in allow[s].items() if b}, tmp / "pairs")
        for card in sorted(c for c, b in allow[s].items() if b):
            with_ = conflicts(card, sorted(ok - set(BASICS) - {card}), tmp / "partners")
            print(f"{s}: {card} is refused beside {len(with_)} cards{': ' if with_ else ''}{', '.join(with_)}")
        rows = read_list(o.lists, s, any_cards=True)
        train = [r for r in rows if r["split"] == "train"]
        have, _ = counts([r["list"] for r in train])
        rep = read_report(o.lists, s)
        closed, more, note = sealed_check(s, rows, rep)
        if note:
            print(note)
        bad += problems(s, rarity, ok, have, allow[s], o.min_decks, freed) + split_problems(s, rows, closed, ok) + more
        if rep["sha256"] != hashlib.sha256((Path(o.lists) / f"{s.lower()}.tsv.gz").read_bytes()).hexdigest():
            bad.append(f"{s}: the list isn't the one its report describes")
        if set(rep["not_playable"]) != set(rarity) - ok:
            bad.append(f"{s}: the list was built with an engine that plays other cards: {sorted(set(rep['not_playable']) ^ (set(rarity) - ok))}")
        left, now = read_left(o.lists, s, rep), engine()
        changed = [k for k in now if rep.get(k) != now[k]]
        for k, v in now.items():
            print(f"{s}: {k} {v} ({'differs from the list' if k in changed else 'as the list'})")
        if changed:
            print(f"{s}: note: another build than the list's (new engine cards need a new list): dealing its decks again")
            bad += retest(s, rep, rows, left, tmp / "again")
        shutil.rmtree(tmp, ignore_errors=True)
        print(f"{s}: {len(rarity)} booster cards, {len(ok)} playable, {len(allow[s])} allowed to be missing, {len(train)} training decks")
    print("\n".join(bad[:200]) if bad else "every draftable card is playable and in training, but for the allowed list")
    sys.exit(1 if bad else 0)


def blocked(left: list[dict] | None) -> dict | str:
    """Left-out decks by reason. A list counts once, however many decks have it."""
    if left is None:
        return "not recorded"
    why = defaultdict(list)
    for r in left:
        why[r["why"]].append(r["list"])
    cant = {r["list"]: r["blockers"].split("|") for r in left if r["why"] == CANT}
    sole = Counter(b[0] for b in cant.values() if len(b) == 1)
    return {"by_reason": {k: {"decks": len(v), "lists": len(set(v))} for k, v in sorted(why.items())},
            "lists_blocked_by_one_card": sum(sole.values()), "lists_blocked_by_several_cards": len(cant) - sum(sole.values()),
            "lists_blocked_only_by": dict(sole.most_common())}


def compare_set(s: str, old: str, new: str, allow: dict[str, str]) -> dict:
    reps = [read_report(f, s) for f in (old, new)]
    lefts = [read_left(f, s, r) for f, r in zip((old, new), reps)]
    lists = [{(r["draft"], r["build"], list_id(r["list"])): r for r in read_list(f, s, any_cards=True)} for f in (old, new)]
    (o_rep, n_rep), (o, n) = reps, lists

    def why(k: tuple, r: dict, side: int) -> tuple[str, list[str]]:
        """Why the deck r is not in that side's list."""
        if lefts[side] is None:
            b = sorted(set(r["list"]) & set(reps[side]["not_playable"]))
            return (CANT, b) if b else ("not recorded", [])
        for x in found[side].get(k, []):
            return x["why"], x["blockers"].split("|") if x["blockers"] else []
        return "not in that build's decks", []

    found = [defaultdict(list), defaultdict(list)]
    for f, left in zip(found, lefts):
        for x in left or []:
            f[x["draft"], x["build"], x["list"]].append(x)
    added, lost = sorted(n.keys() - o.keys()), sorted(o.keys() - n.keys())
    moved = defaultdict(list)
    for k in sorted(o.keys() & n.keys()):
        if o[k]["split"] != n[k]["split"]:
            moved[f"{o[k]['split']} to {n[k]['split']}"].append(n[k]["deck"])
    gone = [{"deck": o[k]["deck"], "split": o[k]["split"], "why": w, "blockers": b} for k in lost for w, b in [why(k, o[k], 1)]]
    trained = {c for r in n.values() if r["split"] == "train" for c in r["list"]}
    beside = {**o_rep.get("allowed", {}), **allow}
    cleared = sorted(set(beside) & trained)
    was, is_ = ({tuple(sorted(p)) for p in r.get("refused_pairs", [])} for r in reps)
    return {
        "builds": [{k: r.get(k) for k in ("sha256", "library_sha256", "card_tables_sha256")} for r in reps],
        "added": {"by_split": dict(Counter(n[k]["split"] for k in added)),
                  "why_not_in_old": dict(Counter(why(k, n[k], 0)[0] for k in added))},
        "lost": {"by_split": dict(Counter(d["split"] for d in gone)), "why_not_in_new": dict(Counter(d["why"] for d in gone)), "decks": gone},
        "changed_assignments": dict(moved),
        "newly_playable": sorted(set(o_rep["not_playable"]) - set(n_rep["not_playable"])),
        "no_longer_playable": sorted(set(n_rep["not_playable"]) - set(o_rep["not_playable"])),
        "blocked": {"old": blocked(lefts[0]), "new": blocked(lefts[1])},
        "exceptions_cleared": cleared, "exceptions_left": sorted(set(allow) - trained),
        "pair_refusals": {"old": o_rep.get("random_match_ups_refused"), "new": n_rep.get("random_match_ups_refused"),
                          "new_ones": sorted(is_ - was), "old_ones_not_seen_again": sorted(was - is_),
                          "exception_pairs_freed": [[c, beside[c]] for c in cleared if beside[c]]}}


def compare(o) -> None:
    allow, F = allowed(), formats()
    print(json.dumps({s: compare_set(s, o.old, o.new, allow[s]) for s in (F.FORMATS[k]["code"] for k in F.SETS)}, indent=1, ensure_ascii=False))


def lobby(o) -> None:
    """Battlesphere's MH3 decks: held-out decks, with every card a held-out deck has, and rares and mythics as often as in all real decks."""
    rarity = booster("MH3")
    want = json.loads((Path(o.lists) / "mh3.report.json").read_text())["all_decks_in_17lands"]["copies_a_deck"]
    held = sorted((r for r in read_list(o.lists, "MH3") if r["split"] == "held" and float(r["wr"] or 0) >= o.min_wr), key=lambda r: r["deck"])
    random.Random(o.seed).shuffle(held)
    n_of = [{r: sum(k for c, k in d["list"].items() if rarity[c] == r) for r in ("rare", "mythic")} for d in held]
    have, _ = counts([d["list"] for d in held])
    pick: list[int] = []
    seen: set[str] = set()
    for c in sorted(have, key=lambda c: (have[c], c)):  # the scarcest cards first
        if c not in seen:
            pick.append(next(i for i, d in enumerate(held) if c in d["list"]))
            seen |= set(held[pick[-1]]["list"])
    if len(pick) > o.n:
        raise SystemExit(f"{len(pick)} decks are needed to show every card: raise --n")
    chosen = set(pick)
    rest = [i for i in range(len(held)) if i not in chosen]
    tot = {r: sum(n_of[i][r] for i in pick) for r in ("rare", "mythic")}
    while len(pick) < o.n:  # next: of the coming 40 decks, the one that brings the averages closest to the real ones
        def off(i: int) -> float:
            return sum(abs((tot[r] + n_of[i][r]) / (len(pick) + 1) - want[r]) / want[r] for r in tot)
        i = min(rest[:40], key=off)
        rest.remove(i)
        pick.append(i)
        tot = {r: tot[r] + n_of[i][r] for r in tot}
    out = Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    for p in out.glob("MH3_*.json"):
        p.unlink()
    for i in pick:
        d = held[i]
        write_deck(out / f"{d['deck']}.json", d["deck"], d["list"], f"17lands MH3 PremierDraft deck {d['draft']}:{d['build']} (CC BY 4.0)")
    _, copies = counts([held[i]["list"] for i in pick])
    print(json.dumps({"decks": len(pick), "different_cards": len(copies), "copies_a_deck": per_rarity(copies, len(pick), rarity), "real": want}))


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("fetch")
    p.add_argument("--corpus", default="data/17lands-corpus")
    p = sub.add_parser("build")
    p.add_argument("--set", choices=("FDN", "MH3", "BLB"), required=True)
    p.add_argument("--all-decks", action="store_true", help="keep decks the engine can't play yet: writes <set>.all.tsv.gz, not a training list")
    p.add_argument("--out", required=True)
    p.add_argument("--corpus", default="data/17lands-corpus")
    p.add_argument("--cross", type=int, default=20000)
    p = sub.add_parser("check")
    p.add_argument("--lists", required=True)
    p.add_argument("--min-decks", type=int, default=1)
    p = sub.add_parser("compare")
    p.add_argument("--old", required=True)
    p.add_argument("--new", required=True)
    p = sub.add_parser("lobby")
    p.add_argument("--lists", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--n", type=int, default=128)
    p.add_argument("--min-wr", type=float, default=0.0, help="only decks of players who win this share or more")
    p.add_argument("--seed", type=int, default=20261225)
    o = ap.parse_args()
    if o.cmd == "fetch":
        Path(o.corpus).mkdir(parents=True, exist_ok=True)
        for s in ("FDN", "MH3", "BLB"):
            for t in ("games", "game_cards"):
                subprocess.run(["curl", "-fsSL", "--retry", "3", "-o", str(Path(o.corpus) / f"{s}.{t}.parquet"), URL.format(t=t, s=s)], check=True)
        return
    {"build": build, "check": check, "compare": compare, "lobby": lobby}[o.cmd](o)


if __name__ == "__main__":
    main()
