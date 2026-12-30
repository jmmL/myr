"""What a network reads about the cards it was trained on stays the same when the engine learns new cards.

A network reads a card as numbers taken from its compiled rules (Env.cards). Some of those numbers are places in a list that all cards of the
pool share, so a new card moves them for old ones: adding 19 MH3 cards on 25 Dec 2026 changed 20 cards the network already knew. The pool
fdnblbmh3 therefore keeps its rows as exp 334's engine gave them (organic/card_rows/fdnblbmh3.npz), for every card that engine could play and
every token. Only cards it couldn't play, and cards added since, are read from the engine in use. Env.cards does this by itself.

  python organic/card_rows.py save POOL_CARDS.txt OUT.npz [BACK...]   with the old engine: its rows, but for cards it doesn't play
                                                             (and BACK, the other sides of such cards, which POOL_CARDS doesn't list)
  python organic/card_rows.py widen SRC.pt DST.pt            with the new engine: a row for each new card, optimizer state included
  python organic/card_rows.py report                         with the new engine: which old cards it would read differently, and the new ones.
                                                             Exit 1 if an old card's rules changed, not only its places in the shared lists,
                                                             and it isn't in card_rows/rules_changed.txt (a card a line, looked at and accepted)

A new card's own vector starts at zero, so the network knows it by its rules until training gives it one. The kept file is in git although
*.npz is ignored. If an engine fix changes what an old card's rules say, networks go on reading the old numbers: the game itself is right.
"""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
KEPT = {"fdnblbmh3": HERE / "card_rows/fdnblbmh3.npz"}
SAME = {"fdnblbmh3": "60510f6e8110df215597a668d42fb35a604dc4ec3a5c120676982d3edbc0ae51"}      # that engine's own tables: nothing to restore
IDS = "cards.ids.weight"
# The numbers that are places in a shared list, all that 19 new cards moved: of a step (ins_f) by its kind (ins_i's first number), since the
# same numbers are amounts, such as damage, in other steps; and one of fx_f
PLACES = {0: (108,), 1: (75, 111), 2: (62, 85, 94, 108)}
FX_PLACE = 92


def sha(tables):
    h = hashlib.sha256()
    for k in sorted(tables):
        h.update(f"{k} {tables[k].dtype} {tables[k].shape}".encode())
        h.update(tables[k].tobytes())
    return h.hexdigest()


def restore(pool, names, tables):
    """Puts the kept rows into tables, in place. Returns the kept cards that the engine would read differently."""
    if pool not in KEPT or sha({k: tables[k] for k in tables if k in KEYS}) == SAME[pool]:
        return []
    if not KEPT[pool].exists():
        raise RuntimeError(f"{KEPT[pool]} is missing: with this engine a network would read old cards differently")
    old = np.load(KEPT[pool])
    n, keep = len(old["names"]), old["keep"]
    if len(names) < n:
        return []       # an engine from before exp 334, with a smaller pool
    if list(old["names"]) != list(names[:n]):
        i = next((i for i, (a, b) in enumerate(zip(old["names"], names)) if a != b), len(names))
        raise RuntimeError(f"pool {pool} doesn't extend the kept one: row {i}")
    moved = np.zeros(n, bool)
    for k in KEYS + CODES:
        if k in tables:
            moved |= (tables[k][:n] != old[k]).reshape(n, -1).any(1)
            tables[k][:n][keep] = old[k][keep]
    return [str(names[i]) for i in np.nonzero(moved & keep)[0]]


KEYS = ("card_f", "ab_i", "ab_f", "ins_i", "ins_f", "card_xi", "fx_i", "fx_f")
CODES = ("ab_code", "ins_code", "tgt_code")     # exp 347: an engine that has them gives them beside the rows above, so they are kept with those


def probe():
    """An Env of the engine in use, for its card list."""
    import tempfile
    from env import Env
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "probe.json"
        p.write_text(json.dumps({"name": "probe", "format": "limited", "cards": [{"name": "Forest", "count": 40}]}))
        return Env([p, p], batch=1)


def rules_changed(pool, names, raw):
    """Kept cards that the engine describes differently in more than their places in shared lists: networks won't see that change."""
    old = np.load(KEPT[pool])
    n, bad = len(old["names"]), np.zeros(len(old["names"]), bool)
    for k in KEYS + CODES:
        if k not in raw or k not in old:
            continue
        d = raw[k][:n] != old[k]
        if k == "ins_f":
            for at, kinds in PLACES.items():
                d[..., at] &= ~np.isin(old["ins_i"][..., 0], kinds)
        elif k == "fx_f":
            d[..., FX_PLACE] = False
        bad |= d.reshape(n, -1).any(1)
    return [str(names[i]) for i in np.nonzero(bad & old["keep"])[0]]


def engine(raw=False):
    """(pool, names, tables) of the engine in use. raw: as it gives them."""
    env = probe()
    out = env.set, list(env.spec["names"]), env.cards(raw=raw)
    env.close()
    return out


def save(cards, out, *backs):
    import tempfile
    from deck_lists import playable
    pool, names, tables = engine(raw=True)
    deck = [c for c in Path(cards).read_text(encoding="utf-8").splitlines() if c and not c.startswith("#")]
    with tempfile.TemporaryDirectory() as t:
        good = playable(deck, Path(t) / "probe")
    if not set(backs) <= set(names) - set(deck):
        raise SystemExit(f"not other sides of this pool: {sorted(set(backs) - (set(names) - set(deck)))}")
    closed = set(deck) - good | set(backs)
    keep = np.array([n not in closed for n in names])
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, names=np.array(names), keep=keep, **{k: tables[k] for k in KEYS + CODES if k in tables})
    print(json.dumps({"pool": pool, "rows": len(names), "kept": int(keep.sum()), "not_kept": sorted(closed), "sha": sha({k: tables[k] for k in KEYS})}, ensure_ascii=False))


def widen(ck, rows):
    """ck with `rows` rows of card vectors (row 0 stands for no card); the new ones and their optimizer state are zero."""
    import torch
    w = ck["state"][IDS]
    add = rows - w.shape[0]
    if add < 0:
        raise SystemExit(f"the network has {w.shape[0]} card rows, this engine only {rows}")

    def grow(t):
        return torch.cat([t, torch.zeros(add, *t.shape[1:], dtype=t.dtype)])
    ck["state"][IDS] = grow(w)
    opt = (ck.get("extra") or {}).get("opt")
    if opt:
        s = opt["state"][list(ck["state"]).index(IDS)]      # the optimizer numbers its parameters in the state's order (start_308.py)
        for k in ("exp_avg", "exp_avg_sq"):
            assert s[k].shape == w.shape, "optimizer state does not match"
            s[k] = grow(s[k])
    return add


def main(a):
    if a[:1] == ["save"] and len(a) >= 3:
        save(*a[1:])
    elif a[:1] == ["widen"] and len(a) == 3:
        import torch
        ck = torch.load(a[1], map_location="cpu", weights_only=False)
        add = widen(ck, len(engine()[1]) + 1)
        torch.save(ck, a[2])
        print(json.dumps({"out": a[2], "new_card_rows": add, "card_rows": ck["state"][IDS].shape[0]}))
    elif a == ["report"]:
        pool, names, tables = engine(raw=True)
        n = len(np.load(KEPT[pool])["names"])
        changed, known = rules_changed(pool, names, tables), HERE / "card_rows/rules_changed.txt"
        changed = [c for c in changed if not known.exists() or c not in known.read_text(encoding="utf-8").splitlines()]
        print(json.dumps({"pool": pool, "rows": len(names), "read_differently_without_the_kept_rows": restore(pool, names, tables), "new": names[n:], "rules_changed": changed}, ensure_ascii=False))
        if changed:
            raise SystemExit(f"networks would go on reading the old rules of {changed}")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    main(sys.argv[1:])
