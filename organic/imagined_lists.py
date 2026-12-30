"""The decks a bot's search imagines its opponent from, for a set whose table of old decks is out of date (MH3: its 6,064 old
training decks held none of the 58 cards added in December 2026, and four more cards were left out for old engines).

The file (organic/formats.json, "imagined_lists") holds the decks themselves: a plain random sample of 17Lands' Premier Draft
training decks, players of every level, as the sealed and the held-out decks a match plays are. No sealed and no held-out deck
is in it, nor one that was held out before 25 Dec 2026. Every draftable card but Disruptor Flute is in
it: a card the sample misses brings one real deck along. Flute decks are left out because dd6b6d05ca and arena-next 82f1426b19
deal such a deck on its own but refuse a game with search when it is in one card table with the rest of the list (30 Dec 2026).
Battlesphere has its own list, of the kind of decks in its lobby (play/make_mh3_decks.py).

  python organic/imagined_lists.py build --set mh3 --lists FOLDER [--n 6064] [--seed 42832]   FOLDER: deck_lists.py's lists
  python organic/imagined_lists.py check --set mh3     the file is whole, every card draftable, none of the sealed decks in it
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import os
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deck_lists as D  # noqa: E402
import formats as F  # noqa: E402

OFF_LIST: set[str] = {"Disruptor Flute"}   # one table of the whole list with it is refused (measured 30 Dec 2026)
COLS = ("deck", "draft", "build", "colors", "main_colors", "size", "cards")
HELD = 8000   # exp 380 drew its positions' decks first, with the same generator


def path(s: str) -> Path | None:
    f = F.FORMATS[s].get("imagined_lists")
    return F.ROOT / f if f else None


def _sha(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def read(s: str) -> list[dict]:
    head, *body = gzip.decompress(path(s).read_bytes()).decode().splitlines()
    if json.loads(head[2:])["body_sha256"] != _sha(body):
        raise SystemExit(f"{path(s)} doesn't match its sha256: it was edited")
    return [r | {"list": D.parse(r["cards"])} for r in csv.DictReader(body, delimiter="\t", quoting=csv.QUOTE_NONE)]


def pool(s: str) -> Path:
    """The pool table the engine reads the imagined decks from: the set's own, or its list written as one. Under the temporary
    folder, not a match's results: Kaggle hands back every file there, and these are 6,064."""
    if not path(s):
        D.check_pool(F.pool(s))
        return F.pool(s).resolve()
    rows = read(s)
    d = Path(tempfile.gettempdir()) / f"imagined-{s}-{hashlib.sha256(path(s).read_bytes()).hexdigest()[:12]}"
    (d / "decks").mkdir(parents=True, exist_ok=True)
    for r in rows:   # several processes of one match write the same files
        f, tmp = d / "decks" / f"{r['deck']}.json", d / "decks" / f"{r['deck']}.{os.getpid()}.tmp"
        D.write_deck(tmp, r["deck"], r["list"], f"17lands {F.FORMATS[s]['code']} PremierDraft deck {r['draft']}:{r['build']} (CC BY 4.0)")
        tmp.replace(f)
    tmp = d / f"pool.{os.getpid()}.tmp"
    tmp.write_text("deck\tsplit\tcolors\tmain_colors\tcards\n" + "".join(
        f"{r['deck']}\ttrain\t{r['colors']}\t{r['main_colors']}\t{r['size']}\n" for r in rows))
    tmp.replace(d / "pool.tsv")
    print(f"imagined opponents on {s}: {len(rows)} decks of {path(s).relative_to(F.ROOT)}", flush=True)
    return (d / "pool.tsv").resolve()


def build(s: str, lists: Path, n: int, seed: int) -> None:
    src = lists / f"{s}.tsv.gz"
    with gzip.open(src, "rt") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    held = {}
    for r in rows:
        if r["split"] == "held" and r["old_eval"] == "0":
            held.setdefault(r["draft"], r)
    rng = random.Random(seed)
    rng.sample(list(held.values()), min(len(held), HELD))
    # FDN's training half holds some drafts the hash would hold out (players of 60%+, trained on before): never imagined
    pick = rng.sample([r for r in rows if r["split"] == "train" and r["old_eval"] == "0" and not D.held_out(r["draft"])], n)
    keep = [r for r in pick if not OFF_LIST & set(D.parse(r["cards"]))]
    have = {c for r in keep for c in D.parse(r["cards"])}
    for c in sorted(set(D.booster(F.FORMATS[s]["code"])) - OFF_LIST - have):   # a sample may miss a rare card: add one real deck with it
        if c not in have:
            r = rng.choice([r for r in rows if r["split"] == "train" and r["old_eval"] == "0" and not D.held_out(r["draft"]) and c in D.parse(r["cards"])])
            keep.append(r)
            have |= set(D.parse(r["cards"]))
    keep.sort(key=lambda r: r["deck"])
    body = ["\t".join(COLS), *("\t".join(r[c] for c in COLS) for r in keep)]
    head = {"set": F.FORMATS[s]["code"], "from_sha256": hashlib.sha256(src.read_bytes()).hexdigest(), "seed": seed, "n": len(keep),
            "without_decks_holding": sorted(OFF_LIST), "body_sha256": _sha(body)}
    path(s).parent.mkdir(parents=True, exist_ok=True)
    with open(path(s), "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0, filename="") as z:   # the same bytes every time
        z.write(("# " + json.dumps(head) + "\n" + "\n".join(body) + "\n").encode())
    print(json.dumps(head))


def check(s: str) -> None:
    rows, code = read(s), F.FORMATS[s]["code"]
    draftable = set(D.booster(code))
    sealed = set()
    if "lists" in F.FORMATS[s].get("sealed", {}):
        import sealed_lists
        sealed = {r["draft"] for r in sealed_lists.read(s)}
    bad = [r["deck"] for r in rows if not set(r["list"]) <= draftable or OFF_LIST & set(r["list"]) or r["draft"] in sealed
           or D.held_out(r["draft"]) or sum(r["list"].values()) < F.FORMATS[s]["min_deck"]]
    if bad or len({r["deck"] for r in rows}) != len(rows):
        raise SystemExit(f"imagined decks that break the rule: {len(bad)}, {bad[:5]}")
    have = {c for r in rows for c in r["list"]}
    print(f"{code}: {len(rows)} imagined decks, {len(have)} of {len(draftable)} cards; missing: {', '.join(sorted(draftable - have)) or 'none'}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["build", "check"])
    ap.add_argument("--set", required=True, choices=[s for s in F.SETS if path(s)])
    ap.add_argument("--lists", type=Path)
    ap.add_argument("--n", type=int, default=6064)
    ap.add_argument("--seed", type=int, default=42832)
    a = ap.parse_args()
    if a.cmd == "check":
        return check(a.set)
    if not a.lists:
        ap.error("build needs --lists")
    build(a.set, a.lists, a.n, a.seed)


if __name__ == "__main__":
    main()
