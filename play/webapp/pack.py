#!/usr/bin/env python3
"""Pack the web app's data into a few files the page can fetch and serve to the program as a read-only file system.

Each bundle is <name>.json (file paths, offsets, sizes, extra directories, files of which only the size is told) and <name>.<n>.bin parts. The common bundle
holds the card data; each card set's bundle holds its bot from play/battlesphere.json (settings, network, rules, the
deck list its search guesses from) and the lobby decks. Deck files are rewritten without their notes.

    python3 pack.py --bots play/battlesphere.json --root ROOT --cards ENGINE/.cards --fit fitting.json --lobby play/decks-aline --out DIST/data

ROOT holds the files that battlesphere.json names; each is checked against its sha256.
"""
import argparse
import hashlib
import json
from pathlib import Path

PART = 2 * 1024 * 1024  # small enough that a broken download costs little
SETS = {"fdn": "fdn", "fdnblbmh3": "mh3"}  # the engine's card sets and the page's names for them
KTABS = {"fdn.ktab", "fdnblb.ktab", "fdnblbmh3.ktab", "manifest.tsv"}


def deck(path):
    d = json.loads(path.read_text())
    d.pop("notes", None)
    return json.dumps(d, separators=(",", ":")).encode()


def check(set_name):
    """The network check's known positions, recorded from this set's network (go/check.go), and the teacher test's lost games, with a lesson and without (go/lesson.go)."""
    here = Path(__file__).resolve().parent
    return [(f"/model/{f}.json", p.read_bytes()) for f in ("check", "lesson", "lesson-none") if (p := here / f"{f}-{set_name}.json").exists()]


def card_files(cards):
    for p in sorted(cards.iterdir()):
        if p.name == "cards.lock" or p.suffix in (".img", ".tok"):
            yield f"/cards/{p.name}", p.read_bytes()
    for p in sorted((cards / "tokenscripts").rglob("*")):
        if p.is_file():
            yield f"/cards/{p.relative_to(cards)}", p.read_bytes()
    for p in sorted((cards / "kernel-tables").rglob("*")):
        if p.name in KTABS:
            yield f"/cards/{p.relative_to(cards)}", p.read_bytes()


def blank_files(cards):
    """The compiled cards are there twice: ir-*.gob.gz and, made from it, ir-*.img. The program reads the second and of the
    first only asks the size, which the second records (engine/cards/image_file.go); so the size is all that is sent."""
    for p in sorted(cards.glob("ir-*.gob.gz")):
        img = p.with_name(p.name.removesuffix(".gob.gz") + ".img")
        size = p.stat().st_size
        if not img.exists() or int.from_bytes(img.read_bytes()[16:24], "little") != size:
            raise SystemExit(f"pack.py: {img.name} was not made from {p.name}: run make compile-cards")
        yield f"/cards/{p.name}", size


def pool_files(pool, at):
    """The bot's closed list (the train split of its pool table) and those decks."""
    src, rows = pool.parent, pool.read_text().splitlines()
    head, rows = rows[0], rows[1:]
    split = head.split("\t").index("split")
    train = [r for r in rows if r.split("\t")[split] == "train"]
    yield f"{at}/pool.tsv", ("\n".join([head] + train) + "\n").encode()
    for r in train:
        name = r.split("\t")[0]
        yield f"{at}/decks/{name}.json", deck(src / "decks" / f"{name}.json")


def write(out, name, files, dirs=(), blank=()):
    index, blob = [], bytearray()
    for path, data in files:
        index.append([path, len(blob), len(data)])
        blob += data
    parts = []
    for i in range(0, len(blob), PART):
        f, data = f"{name}.{i // PART}.bin", bytes(blob[i : i + PART])
        h = hashlib.sha256(data).hexdigest()
        f = f.removesuffix(".bin") + f".{h[:12]}.bin"  # as finish.py
        (out / f).write_bytes(data)
        parts.append({"f": f, "n": len(data), "h": h})
    (out / f"{name}.json").write_text(json.dumps({"files": index, "dirs": list(dirs), "blank": list(blank), "parts": parts, "size": len(blob)}, separators=(",", ":")))
    print(f"{name}: {len(index)} files, {len(blob) / 1e6:.1f} MB")


def bot_files(server, bot, root, fit):
    """A bot's files under /bot, and the entry of battlesphere.json that names them there."""
    options = dict(bot["options"])
    for key, sha in bot["sha256"].items():
        data = (root / options[key]).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise SystemExit(f"pack.py: {options[key]} is not the file battlesphere.json names")
        options[key] = Path(options[key]).name
        yield f"/bot/{options[key]}", data
    table = root / options["pool"]
    pool = table.parent
    at = f"/bot/{pool.name}"
    options["pool"] = f"{pool.name}/pool.tsv"
    files = dict(pool_files(table, at))
    if options["set"] == "fdn":  # the deck botlist's anyDeck names
        name = "FDN_top_00004_RG.json"
        files.setdefault(f"{at}/decks/{name}", deck(pool / "decks" / name))
    yield from files.items()
    entry = {"name": bot["name"], "label": bot["label"], "ckpt": "web", "options": options}
    yield "/bot/battlesphere.json", json.dumps({"server": server, "bots": [entry]}).encode()
    if options["set"] != "fdn":
        yield "/bot/fitting.json", fit.read_bytes()


def main():
    ap = argparse.ArgumentParser()
    for a in ("bots", "root", "cards", "fit", "lobby", "out"):
        ap.add_argument("--" + a, required=True, type=Path)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    folders = a.cards / "cardsfolder"
    dirs = ["/cards/cardsfolder"] + [f"/cards/{d.relative_to(a.cards)}" for d in sorted(folders.rglob("*")) if d.is_dir()]
    write(a.out, "common", card_files(a.cards), dirs, blank_files(a.cards))

    both = json.loads(a.bots.read_text())
    if sorted(b["options"]["set"] for b in both["bots"]) != sorted(SETS):
        raise SystemExit("pack.py: battlesphere.json needs one bot for each of " + ", ".join(SETS))
    lobby = sorted(a.lobby.glob("*.json"))
    for bot in both["bots"]:
        name = SETS[bot["options"]["set"]]
        decks = [p for p in lobby if ("MH3" in p.name) == (name == "mh3")]
        before = sorted((Path(__file__).resolve().parent / "decks-before" / name).glob("*.json"))  # for games begun with them (js/app.js, DECKS)
        files = [*bot_files(both["server"], bot, a.root, a.fit), *check(name), *((f"/decks/{p.name}", deck(p)) for p in decks),
                 *((f"/decks-before/{p.name}", deck(p)) for p in before)]
        write(a.out, name, files)
        names = sorted({c["name"] for p in decks for c in json.loads(p.read_text())["cards"]})
        (a.out / f"{name}-names.json").write_text(json.dumps(names))


if __name__ == "__main__":
    main()
