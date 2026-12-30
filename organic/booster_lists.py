"""The draftable cards of each set and the odds of each card in a pack, from booster pack data.

Rule (30 Dec 2026): we only ever care about the draftable cards in a set. A card is draftable if a play or draft booster of
the set, paper or Arena, can hold it, plus the five basic lands (added from Scryfall where no booster holds them).

  python organic/booster_lists.py --work /tmp/boosters                    every set, into organic/boosters
  python organic/booster_lists.py --work /tmp/boosters --sets MH2 INR

Pack contents: github.com/taw/magic-sealed-data (the data behind MTGJSON's booster field), at the commit SEALED_REV. It names cards by
set and collector number only, so names and rarity come from Scryfall; the answers are kept in --work/scryfall.json and reused.

Writes <out>/<SET>.tsv (card, set, number, rarity) and <out>/odds/<SET>.json.gz: for each booster its layouts (weight, cards taken
from each sheet) and its sheets (card, set, number, foil, weight). To draw a pack, pick a layout by weight, then cards from each sheet
by weight without repeating a name in one sheet. The source says some odds are only approximate, and it does not simulate real print
collation or colour balancing. Lists and odds name a two-faced, split or Room card by its first half, as deck_lists.py does.

A list that is already there and would change is left alone and reported, unless --replace is given.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import subprocess
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOOSTERS = ROOT / "organic/boosters"
SEALED_URL = "https://github.com/taw/magic-sealed-data"
SEALED_REV = "cd85cb1307f1a089c1db9c930bf45b5c806f6864"  # 24 Dec 2026
# NEO's and INR's set boosters or collector boosters aren't draft boosters; MH2 has no play booster and was never drafted on Arena
SETS = {
    "FDN": ("fdn-play", "fdn-play-arena"),
    "MH3": ("mh3-play", "mh3-play-arena"),
    "BLB": ("blb-play", "blb-play-arena"),
    "DSK": ("dsk-play", "dsk-play-arena"),
    "MH2": ("mh2-draft",),
    "NEO": ("neo-draft", "neo-arena"),
    "EOE": ("eoe-play", "eoe-play-arena"),
    "INR": ("inr-play",),
}
BASICS = ("Plains", "Island", "Swamp", "Mountain", "Forest")


def sealed_data(work: Path) -> dict[str, dict]:
    repo = work / "magic-sealed-data"
    if not repo.exists():
        subprocess.run(["git", "clone", "--quiet", "--no-checkout", SEALED_URL, str(repo)], check=True)
    # read the file out of the pinned commit, whatever the clone has checked out
    blob = subprocess.run(["git", "-C", str(repo), "show", f"{SEALED_REV}:sealed_extended_data.json"], check=True,
                          capture_output=True).stdout
    return {p["code"]: p for p in json.loads(blob)}


def post(ids: list[dict]) -> dict:
    req = urllib.request.Request("https://api.scryfall.com/cards/collection", json.dumps({"identifiers": ids}).encode(),
                                 {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "booster-lists/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def scryfall_number(n: str) -> str:
    """The pack data numbers the front of a two-faced card "100a"; Scryfall numbers the card "100"."""
    return n[:-1] if n.endswith("a") and n[:-1].isdigit() else n


def cards_of(keys: set[tuple[str, str]], cache: Path) -> dict[tuple[str, str], dict]:
    """(set, Scryfall number) -> Scryfall's name and rarity."""
    known = {tuple(k.split(":", 1)): v for k, v in json.loads(cache.read_text()).items()} if cache.exists() else {}
    todo = sorted(keys - set(known))
    for i in range(0, len(todo), 75):
        for c in post([{"set": s, "collector_number": n} for s, n in todo[i:i + 75]])["data"]:
            known[c["set"], c["collector_number"]] = {"name": c["name"].split(" // ")[0], "rarity": c["rarity"]}
        time.sleep(0.15)
    cache.write_text(json.dumps({f"{s}:{n}": v for (s, n), v in sorted(known.items())}))
    lost = sorted(keys - set(known))
    if lost:
        raise SystemExit(f"Scryfall knows no card for {len(lost)} printings of the pack data, such as {lost[:10]}")
    return known


def number_key(n: str) -> tuple:
    digits = "".join(c for c in n if c.isdigit())
    return (int(digits or 0), n)


def printings(data: dict, boosters: tuple) -> set[tuple[str, str]]:
    return {(c["set"], scryfall_number(c["number"])) for b in boosters for s in data[b]["sheets"].values() for c in s["cards"]}


def rows_of(s: str, keys: set, cards: dict, kept: dict) -> list[dict]:
    """One row a card name. The printing shown is the one the list in organic/boosters shows, else the set's own lowest number."""
    by_name: dict[str, list] = {}
    for k in keys:
        by_name.setdefault(cards[k]["name"], []).append(k)
    out = []
    for name in sorted(by_name):
        have = by_name[name]
        old = kept.get(name)
        if old and (old["set"], old["number"]) in have:
            k = (old["set"], old["number"])
        else:
            k = min(have, key=lambda k: (k[0] != s.lower(), k[0], number_key(k[1])))
        # a list that is there keeps what it calls its basic lands (BLB's says "common")
        rarity = old["rarity"] if old and (name in BASICS or old["rarity"] == "basic") else "basic" if name in BASICS else cards[k]["rarity"]
        out.append({"card": name, "set": k[0], "number": k[1], "rarity": rarity})
    return out


def odds_of(data: dict, boosters: tuple, cards: dict) -> dict:
    out = {"source": SEALED_URL, "commit": SEALED_REV, "boosters": {}}
    for b in boosters:
        p = data[b]
        out["boosters"][b] = {
            "layouts": [{"weight": x["weight"], "sheets": x["sheets"]} for x in p["boosters"]],
            "sheets": {name: {"total_weight": s["total_weight"], "balance_colors": bool(s.get("balance_colors")),
                              "cards": [[cards[c["set"], scryfall_number(c["number"])]["name"], c["set"], scryfall_number(c["number"]), int(c["foil"]), c["weight"]]
                                        for c in s["cards"]]}
                       for name, s in p["sheets"].items()}}
    return out


def read_list(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    with open(path) as f:
        return {r["card"]: r for r in csv.DictReader(f, delimiter="\t")}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", type=Path, required=True, help="folder for the downloaded data")
    ap.add_argument("--out", type=Path, default=BOOSTERS)
    ap.add_argument("--replace", action="store_true", help="overwrite a list that would change")
    ap.add_argument("--sets", nargs="+", default=list(SETS), choices=list(SETS))
    a = ap.parse_args()
    a.work.mkdir(parents=True, exist_ok=True)
    (a.out / "odds").mkdir(parents=True, exist_ok=True)
    data = sealed_data(a.work)
    keys = {s: printings(data, SETS[s]) for s in a.sets}
    cards = cards_of(set().union(*keys.values()), a.work / "scryfall.json")
    kept_back = []
    for s in a.sets:
        old = read_list(a.out / f"{s}.tsv") or read_list(BOOSTERS / f"{s}.tsv")
        rows = rows_of(s, keys[s], cards, old)
        have = {r["card"] for r in rows}
        missing = [b for b in BASICS if b not in have]
        if missing:  # a draft always has the basic lands, also when no booster holds them
            for c in post([{"name": b, "set": s.lower()} for b in missing])["data"]:
                rows.append({"card": c["name"], "set": c["set"], "number": c["collector_number"], "rarity": "basic"})
            rows.sort(key=lambda r: r["card"])
            have |= set(missing) & {r["card"] for r in rows}
            if not set(BASICS) <= have:
                raise SystemExit(f"{s}: Scryfall has no basic lands for the set")
        text = "".join("\t".join(x) + "\n" for x in [("card", "set", "number", "rarity"), *[tuple(r.values()) for r in rows]])
        path = a.out / f"{s}.tsv"
        keep = path.exists() and path.read_text() != text and not a.replace
        if not keep:
            path.write_text(text)
            with open(a.out / "odds" / f"{s}.json.gz", "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0, filename="") as z:
                z.write(json.dumps(odds_of(data, SETS[s], cards), sort_keys=True, separators=(",", ":")).encode())
        by_set: dict[str, int] = {}
        for r in rows:
            by_set[r["set"]] = by_set.get(r["set"], 0) + 1
        line = f"{s}: {len(rows)} cards ({', '.join(f'{n} {k}' for k, n in sorted(by_set.items()))})"
        if old:
            new = {r["card"]: r for r in rows}
            changed = sorted(c for c in set(old) & set(new) if old[c] != new[c])
            line += (f"; against the list there was: {len(set(new) - set(old))} more, {len(set(old) - set(new))} fewer, "
                     f"{len(changed)} rows changed" + ("" if changed or set(new) != set(old) else " (same cards and rows)"))
        if keep:
            kept_back.append(s)
        print(line + (" NOT WRITTEN: run again with --replace" if keep else ""))
        if old:
            for label, names in (("only in the new list", set(new) - set(old)), ("only in the old list", set(old) - set(new))):
                for c in sorted(names):
                    r = (new if c in new else old)[c]
                    print(f"  {label}: {c} ({r['set']} {r['number']}, {r['rarity']})")
            for c in changed:
                print(f"  row changed: {c}: {tuple(old[c].values())[1:]} -> {tuple(new[c].values())[1:]}")
    if kept_back:
        raise SystemExit(f"not written: {', '.join(kept_back)}")


if __name__ == "__main__":
    main()
