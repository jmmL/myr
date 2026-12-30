#!/usr/bin/env python3
"""Gives the bots in use a place for cards that are new in the engine. play/battlesphere.sh cards runs this.

    widen_bots.py --engine GORGE --lib LIBORGANIC --data DATA --changed FILE [--list play/battlesphere.json]

A network numbers the cards of its set, and an engine with more cards refuses it. For each bot of the list whose network has
fewer cards than the engine, this writes a wider one beside it (cards-N/, a new folder each time) and names it in the list: every number of the old
network as it is, and for each new card what the network makes of its rules, without a vector of the card's own
(organic/card_rows.py). So the bot plays as before with the cards it knew. FILE lists cards (set, tab, name) that the engine
now describes differently, looked at by a person: they are read anew too, where card_rows.py doesn't keep the old reading. Other cards
the network knew keep their numbers even where new cards moved a place in a shared list; card_list names the cards it has. Needs torch, and each network's checkpoint in DATA.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
GROWS = ("card", "ab")  # the tables with rows for cards; ab has some for each
MOVED = 0.05  # of the cards at most have a place in a shared list that moves; 20 of 941 did with 19 new cards
CLOSE = 1e-3  # two machines give the same table to about 2e-5; a card read differently is off by far more


def read(path):
    """(magic, header, tables) of a network for the engine (organic/export_go.py)."""
    b = Path(path).read_bytes()
    n = struct.unpack("<I", b[6:10])[0]
    head, f = json.loads(b[10 : 10 + n]), np.frombuffer(b, "<f4", offset=10 + n)
    return b[:6], head, {k: f[o : o + int(np.prod(s))].reshape(s) for k, (o, s) in head["tensors"].items()}


def write(path, magic, cfg, tables):
    at, off = {}, 0
    for k, v in tables.items():
        at[k] = [off, list(v.shape)]
        off += v.size
    h = json.dumps({"cfg": cfg, "tensors": at}).encode()
    Path(path).write_bytes(magic + struct.pack("<I", len(h)) + h + b"".join(v.astype("<f4").tobytes() for v in tables.values()))


def joined(old, new, names, changed=()):
    """old's tables with new's rows for the cards old doesn't have and for those in changed. names: the engine's cards, in order."""
    if set(old) != set(new):
        raise SystemExit(f"not the same network: {sorted(set(old) ^ set(new))}")
    out, had = {}, len(old["card"])
    for k, v in old.items():
        w = new[k]
        if k not in GROWS:
            if v.shape != w.shape or np.abs(v - w).max(initial=0) > CLOSE:
                raise SystemExit(f"the checkpoint is not this network's: {k} differs")
            out[k] = v
            continue
        a, b = v.reshape(had, -1), w.reshape(len(names) + 1, -1)
        off = np.abs(a - b[:had]).max(1) > CLOSE
        anew = np.array([i > 0 and names[i - 1] in changed for i in range(had)])
        kept = [names[i - 1] if i else "no card" for i in np.nonzero(off & ~anew)[0]]
        if len(kept) > max(MOVED * had, 3):  # not places moved by a few new cards: another network or another way to read cards
            raise SystemExit(f"the checkpoint and the network disagree on {len(kept)} cards with the same rules: {kept[:20]}")
        if kept and k == "card":
            print(f"  numbers kept although new cards moved places in shared lists: {kept}")
        out[k] = np.concatenate([np.where((off & anew)[:, None], b[:had], a), b[had:]]).reshape(-1, *v.shape[1:])
    return out


def export(ck, wide, out):
    """In its own process, as the engine's library is told the card set once: the checkpoint, wider, and its tables."""
    sys.path.insert(0, str(ROOT / "organic"))
    import card_rows
    import export_go
    import torch
    from model import load

    env = card_rows.probe()
    names, tables = list(env.spec["names"]), env.cards()
    c = torch.load(ck, map_location="cpu", weights_only=False)
    card_rows.widen(c, len(names) + 1)
    torch.save(c, wide)
    export_go.write(Path(out), load(wide, env.spec, tables).eval(), tables["ab_i"].shape[1])
    Path(out + ".names").write_text(json.dumps(names))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def card_list(names):
    """A short name for the cards and their order; cardList in play/aline/cards_test.go checks it."""
    return hashlib.sha256("".join(n + "\n" for n in names).encode()).hexdigest()[:12]


def renamed(text, bot, ckpt, gonet, digest, cards=""):
    """The list with bot's new files, its layout kept. crowned_net stays the network that won the match. cards: card_list, if it got more."""
    at = text.index(f'"name": "{bot["name"]}"')
    end = text.find('"name":', at + 1)
    part, rest = (text[at:end], text[end:]) if end > 0 else (text[at:], "")
    new = [(f'"gonet": "{bot["options"]["gonet"]}"', f'"gonet": "{gonet}"'), (f'"gonet": "{bot["sha256"]["gonet"]}"', f'"gonet": "{digest}"')]
    line = f'"ckpt": "{ckpt}"' + ("" if "crowned_net" in bot else f',\n   "crowned_net": "{bot["sha256"]["gonet"]}"')
    if cards and "card_list" not in bot:
        line += f',\n   "card_list": "{cards}"'
    elif cards:
        new.append((f'"card_list": "{bot["card_list"]}"', f'"card_list": "{cards}"'))
    for a, b in [(f'"ckpt": "{bot["ckpt"]}"', line), *new]:
        assert part.count(a) == 1, a
        part = part.replace(a, b)
    return text[:at] + part + rest


def main():
    p = argparse.ArgumentParser()
    for a in ("--engine", "--lib", "--data", "--changed"):
        p.add_argument(a, required=True, type=lambda s: Path(s).resolve())
    p.add_argument("--list", type=Path, default=ROOT / "play/battlesphere.json")
    a = p.parse_args()
    changed = [line.split("\t") for line in a.changed.read_text().splitlines()]
    bots = json.loads(a.list.read_text())["bots"]
    for bot in (b for b in bots if "cut_from" in b):  # before anything is written
        import cut_bot

        source = next(b for b in bots if b["name"] == bot["cut_from"])
        cut_bot.rows(cut_bot.pool(a.engine, bot["options"]["set"]), cut_bot.pool(a.engine, source["options"]["set"]))
    for bot in bots:
        if "cut_from" in bot:
            continue  # a copy of another bot's network without the other sets' cards: recut below
        o = bot["options"]
        old = a.data / o["gonet"]
        if sha(old) != bot["sha256"]["gonet"]:
            raise SystemExit(f"{old} is not the network the list names")
        ids = (a.engine / f"dirac/cardset/pools/{o['set']}/ids.tsv").read_text().splitlines()
        cards = sum(not s.startswith("#") for s in ids if s)
        magic, head, tables = read(old)
        redo = [n for s, n in changed if s == o["set"]]
        if len(tables["card"]) == cards + 1 and not redo:
            print(f"{bot['name']}: has all {cards} cards")
            continue
        base = re.sub(r"/cards-\d+(-\d+)?$", "", str(Path(o["gonet"]).parent))
        to = next(d for i in range(1, 99) if not (a.data / (d := f"{base}/cards-{cards}" + (f"-{i}" if i > 1 else ""))).exists())
        gonet, ckpt = f"{to}/{Path(o['gonet']).name}", f"{to}/{Path(bot['ckpt']).name}"
        (a.data / to).mkdir()
        tmp = str(a.data / gonet) + ".new"
        env = {**os.environ, "ORGANIC_LIB": str(a.lib), "ORGANIC_SET": o["set"], "GORGE_CARDS": str(a.engine / ".cards")}
        env.pop("ORGANIC_PLCTR", None)
        if o.get("plctr"):
            env["ORGANIC_PLCTR"] = "1"
        try:
            subprocess.run([sys.executable, __file__, "export", str(a.data / bot["ckpt"]), str(a.data / ckpt), tmp], env=env, check=True)
            names = json.loads(Path(tmp + ".names").read_text())
            assert len(names) == cards, (len(names), cards)
            write(a.data / gonet, magic, head["cfg"], joined(tables, read(tmp)[2], names, redo))
        except BaseException:
            shutil.rmtree(a.data / to)  # made above
            raise
        for f in (tmp, tmp + ".names"):
            Path(f).unlink()
        a.list.write_text(renamed(a.list.read_text(), bot, ckpt, gonet, sha(a.data / gonet), card_list(names) if cards + 1 > len(tables["card"]) else ""))
        print(f"{bot['name']}: {names[len(tables['card']) - 1:]} added, {len(redo)} looked at again, in {a.data / gonet}")
    recut(a)


def recut(a):
    """Each bot with cut_from has that bot's network without the other sets' cards (cut_bot.py). Made again when its own set
    got cards, or one of them is to be read anew; otherwise the cut of a widened network is the copy it has."""
    import cut_bot

    bots = json.loads(a.list.read_text())["bots"]
    changed = {line.split("\t")[0] for line in a.changed.read_text().splitlines()}
    for bot in (b for b in bots if "cut_from" in b):
        o = bot["options"]
        source = next(b for b in bots if b["name"] == bot["cut_from"])
        fdn, joint = cut_bot.pool(a.engine, o["set"]), cut_bot.pool(a.engine, source["options"]["set"])
        old = read(a.data / o["gonet"])[2]
        if len(old["card"]) == len(fdn) + 1 and o["set"] not in changed:
            print(f"{bot['name']}: has all {len(fdn)} cards")
            continue
        magic, head, tables = read(a.data / source["options"]["gonet"])
        base = re.sub(r"/cards-\d+(-\d+)?$", "", str(Path(o["gonet"]).parent))
        to = next(d for i in range(1, 99) if not (a.data / (d := f"{base}/cards-{len(fdn)}" + (f"-{i}" if i > 1 else ""))).exists())
        gonet = f"{to}/{Path(o['gonet']).name}"
        (a.data / to).mkdir(parents=True)
        write(a.data / gonet, magic, head["cfg"], cut_bot.cut(tables, cut_bot.rows(fdn, joint)))
        a.list.write_text(renamed(a.list.read_text(), bot, bot["ckpt"], gonet, sha(a.data / gonet), card_list(fdn)))
        print(f"{bot['name']}: cut again, in {a.data / gonet}")


if __name__ == "__main__":
    export(*sys.argv[2:]) if sys.argv[1:2] == ["export"] else main()
