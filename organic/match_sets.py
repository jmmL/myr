"""One match on several sets: a new bot against today's bots, read as one result. The sets are those of organic/formats.json
(Foundations and MH3 so far); a plan names the ones it plays.

From 24 Dec 2026 every network is trained on both sets, so one new bot can replace the Foundations champion and the MH3
bot. Everything about a match is in one plan file, everything about a bot in one bot file:

  plan  organic/matches/NAME.json
        new, old {fdn, mh3}   bot files; the old bot may be a different one on each set. "new": "old" is a test of a search
                              setting: the new bot is the old one on each set, plus
        change                engine settings for the new bot alone: {name: value} for settings the engine keeps per bot
                              (PER_BOT; exp 319)
        budget                with "new": "old", instead of "change" (exp 340): N, the new bot's limits on imagined games are N
                              times the old one's: worlds an option, and network answers a move where that has a limit
        opening_rules         false leaves both bots' opening rules out (a comparison of networks); default true
        mode                  "search" (as the bots are played) or "raw" (no search, for screens)
        sets {fdn, mh3}       decks ("open", or "sealed" for a crown match), pairs, seed. With the rule "promote" also role:
                              "target" (the default), or "legacy" for a set that only mustn't get worse, which may have
                              fewer pairs than the last look
        looks                 [[pairs per set, z], ...]: the sets are read together at each look; a legacy set with fewer
                              pairs has the same share of its own played at each
        rule                  "average" (the rule for crowns, 24 Dec 2026), "both", "separate", "no_worse" (for a
                              faster bot), "promote" (a searched check before a bot replaces another) or null (see RULES)
        max_loss              "average", "no_worse": the loss in points that must be ruled out on each set
        max_loss_average      "no_worse": the loss in points that must be ruled out on the average of the two sets
        max_loss_pooled       "promote": the loss in points that must be ruled out on the legacy sets taken together
        max_slower            search: the new bot's time per move may be at most this many times the old one's
        extra {fdn, mh3}      optional engine settings of this match alone, on top of the two bots' own. It can't contradict what a
                              bot file says: use "change", or another bot file
  bot   organic/bots/NAME.json
        net                   .orgw file in the joint format (ORGANIC_SET=fdnblbmh3); net_sha256 if it should be checked
        worlds                imagined games a candidate: a number, or one for each set
        rules {fdn, mh3}      opening rules for each set: {"open_rule", "bottom_rule"}, or {"from": 313's rules.json}
        search_settings {fdn, mh3}  what the bot's search has on top of the base below; {} for nothing. Needed for a match
                              with search
        raw_settings          the switches it plays with without search

Each seat plays its own bot file's settings on top of one base: a9's search on Foundations (exp 305), the MH3 bot's on MH3
(exp 298), on both seats: 311 gave the two fixes to the dealing of hidden cards to its new bot alone (found by exp 319).
Training decks only are imagined.

  match_sets.py check --plan P            the files and the engine have everything the plan names
  match_sets.py play  --plan P --set fdn --from A --to B     resumable; one line a pair in OUT/s/SET/p_A_B.jsonl
  match_sets.py read  --plan P [--look N] each set, their average and the verdict under every rule; the plan's own rule
                                          is the verdict. Exits 1 when an early look ends the match. Also the score by the
                                          colours and the speed of the decks, which no verdict uses
  match_sets.py power --plan P            the chance of a win for a few true gains, under each rule
  match_sets.py resolve --bot B [--write] everything the bot plays with on each set, one seat, files with their sha256:
                                          organic/bots/resolved/NAME.json, which Battlesphere is compared with. Without
                                          --write: fails if that file is out of date
  match_sets.py jobs  --plan P            Kaggle jobs for the queue (held), to stdout
organic/run_sets.sh runs these with the right environment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import formats as F  # noqa: E402
import imagined_lists  # noqa: E402
import search_248 as s248  # noqa: E402
import slices  # noqa: E402
from anchor_280 import decks as fdn_decks, paired_deals  # noqa: E402
from match_205 import rows_of, score, sha  # noqa: E402
from match_289 import need_vec  # noqa: E402
from match_305 import seat_times  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SETS = F.SETS   # every set there is, in the registry's order; a plan plays the ones in its "sets" (sets_of)
RULES = {
    "average": "the average of the two sets is above 50%, and a loss of more than max_loss points is ruled out on each",
    "both": "each set on its own is above 50%",
    "separate": "each set has its own champion: a win on one set takes that set's crown only",
}
NO_WORSE = {"no_worse": "a loss of more than max_loss_average points is ruled out on the average of the two sets, and one of more than "
                        "max_loss points on each"}   # judged only when the plan asks for it
PROMOTE = {"promote": "the average of the target sets is above 50% with a loss of more than max_loss points ruled out on each, and a "
                      "loss of more than max_loss_pooled points is ruled out on the legacy sets taken together"}   # only if asked
ALL_RULES = {**RULES, **NO_WORSE, **PROMOTE}
PER_BOT = ("playout_stop_steps", "playout_stop_early_z", "playout_drop_z", "playout_drop_from", "playout_max_asks")   # [new bot's, old bot's]
MIN_THERE = 0.97       # share of a look's pairs that must have been tried on each set
MAX_CRASH, MAX_STOP, MAX_REFUSED = 0.002, 0.01, 0.05   # exp 311's limits, on each set
RAW_CHUNK = 100        # pairs an engine plays together without search
# How the engine keeps a bot's setting (gorge organic/env.go). PAIRS: [new bot's, old bot's]. TWINS: the old bot's is opp_NAME.
# SHARED: one value for both seats, so two bots can't differ in it, unless the setting it belongs to is off for one of them
# (None: it never changes a move). A setting in none of the three is refused: add it here after reading env.go.
PAIRS = (*PER_BOT, "look_ext", "keep_hand", "solver", "sac_mana", "sac_treasure", "playout_look_tau", "playout_look_greedy", "playout_look_unsure")
TWINS = ("playout_tau", "playout_stop_z", "playout_stop_eq", "playout_turns", "playout_depth", "playout_temp", "playout_prior_floor",
         "unbiased_deal", "seen_worlds", "all_options")
SHARED = {"look_ext_rule": "look_ext", "look_ext_combat_cap": "look_ext", "look_ext_stack_cap": "look_ext", "look_ext_reply": "look_ext",
          "cache_key128": None}
ZERO_COPIES = ("playout_tau", "playout_turns", "playout_depth")   # a missing or 0 opp_ twin of these is the new bot's value
SPEED = ("playout_batch", "look_cache_mb", "playout_cache_mb", "opp_belief_pool", "opp_belief_pools")   # never in key()

WIDENED = {"organic/bots/c1.json": "organic/bots/c1w.json"}   # the same bot, its network widened for engines that play every card


# ---------------------------------------------------------------- the plan and the bots

def own(settings, where):
    """One seat's settings {name: value}. A bot file may also give them as a match has them, for two seats of the same bot."""
    out = {}
    for k, v in settings.items():
        if k.startswith("opp_") and k[4:] in TWINS:
            if settings.get(k[4:]) != v:
                raise SystemExit(f"{where}: {k} differs from {k[4:]}, but a bot file describes one bot")
            continue
        if k not in (*PAIRS, *TWINS, *SHARED):
            raise SystemExit(f"{where}: match_sets.py doesn't know how the engine keeps {k} (PAIRS, TWINS, SHARED)")
        if k in PAIRS and isinstance(v, list):
            if len(v) != 2 or v[0] != v[1]:
                raise SystemExit(f"{where}: {k} has two values, but a bot file describes one bot")
            v = v[0]
        if k in ZERO_COPIES and not v:
            raise SystemExit(f"{where}: {k} is 0, which the engine reads as the other bot's value")
        out[k] = v
    return out


def settings_of(b, side):
    """-> (with search or None if the file doesn't say, without search)."""
    s = (b.get("search_settings") or {}).get(side)
    # without search the file's pairs are [this bot's, an older network's], as ladder_sets.py plays them
    raw = {k: v[0] if k in PAIRS and isinstance(v, list) else v for k, v in (b.get("raw_settings") or {}).items()}
    raw, s = own(raw, f"{b['name']}'s raw_settings"), None if s is None else own(s, f"{b['name']}'s search_settings for {side}")
    bad = [k for k, v in raw.items() if s is not None and s.get(k) != v]
    if bad:
        raise SystemExit(f"{b['name']}'s search_settings for {side} lack {', '.join(bad)} of its raw_settings, or differ: a bot has its switches with search too")
    return s, raw


def bot(path, side):
    b = json.loads((ROOT / path).read_text())
    worlds = b.get("worlds", 64)
    r = (b.get("rules") or {}).get(side) or {}
    if "from" in r:
        got = json.loads((ROOT / r["from"]).read_text())
        if got["net_sha256"] != hashlib.sha256((ROOT / b["net"]).read_bytes()).hexdigest():
            raise SystemExit(f"{r['from']} was fitted to another network than {b['net']}")
        r = got
    search, raw = settings_of(b, side)
    return {"name": b["name"], "net": b["net"], "net_sha256": b.get("net_sha256", ""), "search": search, "raw": raw,
            "worlds": worlds[side] if isinstance(worlds, dict) else worlds,
            "open_rule": r.get("open_rule", ""), "bottom_rule": r.get("bottom_rule", "")}


def sets_of(p):
    return tuple(k for k in SETS if k in p["sets"])


def legacy_of(p):
    return tuple(k for k in sets_of(p) if p["sets"][k].get("role") == "legacy")


def pairs_at(p, side, n):
    """How many of this set's pairs are read at the look of n pairs: all sets alike, but a legacy set with fewer pairs."""
    return n * p["sets"][side]["pairs"] // p["looks"][-1][0]


def load(path):
    p = json.loads(Path(path).read_text())
    p = {"mode": "search", "opening_rules": True, "rule": None, "max_loss": 1.5, "max_slower": 1.10, "extra": {}, "change": {}, "budget": 0, **p}
    p["name"] = Path(path).stem
    bad = [k for k in p["sets"] if k not in SETS or k not in p["old"]]
    if bad or not p["sets"] or p["mode"] not in ("search", "raw") or p["rule"] not in (None, *ALL_RULES):
        raise SystemExit(f"{path}: needs new, and old and sets for sets among {SETS}, mode search or raw, rule {list(ALL_RULES)} or null")
    if (p["new"] == "old") != bool(p["change"] or p["budget"]) or set(p["change"]) - set(PER_BOT) or (p["change"] or p["budget"]) and p["mode"] != "search":
        raise SystemExit(f'{path}: "new": "old" goes with a "change" of {PER_BOT} or a "budget", in mode search')
    if p["budget"] and (p["change"] or type(p["budget"]) is not int or p["budget"] < 2):
        raise SystemExit(f'{path}: "budget" is a whole number from 2, without a "change"')
    if p["rule"] == "no_worse" and "max_loss_average" not in p:
        raise SystemExit(f"{path}: no_worse needs max_loss_average")
    if p["rule"] is not None and len(p["sets"]) < 2:
        raise SystemExit(f"{path}: a rule needs at least two sets (a match on one set has \"rule\": null)")
    for k in sets_of(p):
        q = p["sets"][k]
        if q.get("decks") not in ("open", "sealed") or q["decks"] == "sealed" and not F.FORMATS[k].get("sealed"):
            kinds = '"open" or "sealed"' if F.FORMATS[k].get("sealed") else '"open" only: it has no sealed decks'
            raise SystemExit(f"{path}: {k} has decks {kinds}")
        if q.get("role", "target") not in ("target", "legacy") or "role" in q and p["rule"] != "promote":
            raise SystemExit(f'{path}: "role" is "target" or "legacy", with the rule "promote"')
    if p["rule"] == "promote" and ("max_loss_pooled" not in p or not legacy_of(p) or len(legacy_of(p)) == len(sets_of(p))):
        raise SystemExit(f'{path}: "promote" needs max_loss_pooled, a target set and a set with "role": "legacy"')
    p["looks"] = [(int(n), float(z)) for n, z in p["looks"]]
    last = p["looks"][-1][0]
    if p["looks"] != sorted(p["looks"]) or any(p["sets"][k]["pairs"] != last and not (k in legacy_of(p) and 0 < p["sets"][k]["pairs"] < last)
                                               for k in sets_of(p)):
        raise SystemExit("the last look must be every set's number of pairs (a legacy set's may be smaller)")
    return p


def eval_decks(side, which):
    spec = F.FORMATS[side].get("sealed", {})
    if which == "open" and F.FORMATS[side].get("open_lists"):   # every held-out deck of the complete list
        return list_decks(side)
    if which == "sealed" and "lists" in spec:   # the crown decks are their own file
        import sealed_lists
        return sealed_lists.deck_files(side)
    if "manifest" in spec:   # sealed decks are marked in the old pool (exp 280)
        return fdn_decks(which)
    return s248.eval_decks(F.pool(side))


def open_list(side):
    return Path(F.FORMATS[side]["open_lists"]) / f"{F.FORMATS[side]['code'].lower()}.tsv.gz"


def list_decks(side):
    """The list's held-out decks as deck files, written under the temporary folder (Kaggle hands back every file of the run)."""
    import deck_lists as D
    src = ROOT / open_list(side)
    out = Path(tempfile.gettempdir()) / f"open-{side}-{file_sha(src)[:12]}"
    out.mkdir(parents=True, exist_ok=True)
    crown = D.sealed_drafts(F.FORMATS[side]["code"])[0]   # held back for crown matches, though the list was built before they were drawn
    rows = sorted((r for r in D.read_list(str(src.parent), F.FORMATS[side]["code"]) if r["split"] == "held" and r["draft"] not in crown),
                  key=lambda r: r["deck"])
    files = []
    for r in rows:
        f, tmp = out / f"{r['deck']}.json", out / f"{r['deck']}.{os.getpid()}.tmp"
        if not f.exists():   # several processes of one match write the same files
            D.write_deck(tmp, r["deck"], r["list"])
            tmp.replace(f)
        files.append(f)
    return files


def seats(p, side):
    old = p["old"][side]
    two = bot(old if p["new"] == "old" else p["new"], side), bot(old, side)
    if p["new"] == "old":
        two[0]["name"] += " + " + (f"{p['budget']}x the limits" if p["budget"] else ", ".join(f"{k} {v}" for k, v in p["change"].items()))
        two[0]["worlds"] *= p["budget"] or 1
    for b in two if not p["opening_rules"] else ():
        b.update(open_rule="", bottom_rule="")
    return two


def add_own(ex, mine, names):
    """Puts each bot's own settings (mine: the new bot's, the old one's) into the engine's, each on its own seat."""
    for k in dict.fromkeys([*mine[0], *mine[1]]):
        has = [k in m for m in mine]
        if k in SHARED:
            gate = SHARED[k]
            if mine[0][k] != mine[1][k] if all(has) else gate and mine[has.index(False)].get(gate):   # the bot without k would get it
                raise SystemExit(f"{' and '.join(names)} differ in {k}, which the engine has once for both seats")
            ex[k] = mine[0][k] if has[0] else mine[1][k]
        elif k in PAIRS:
            zero = type(next(m[k] for m in mine if k in m))()
            ex[k] = [m.get(k, was) for m, was in zip(mine, ex.get(k, [zero, zero]))]
        else:
            for t in ("playout_turns", "playout_depth") if k in ("playout_turns", "playout_depth") else ():
                ex.setdefault(f"opp_{t}", ex[t])   # the engine gives a missing one the new bot's value, and reads the two together
            for m, name in zip(mine, (k, f"opp_{k}")):
                if k in m:
                    ex[name] = m[k]


def seat(ex, i):
    """What one seat plays with, under the new bot's names (i: 0 the new bot, 1 the old one)."""
    two = (*PAIRS, "go_net", "open_rule", "bottom_rule")
    one = {k: v[i] if isinstance(v, list) and k in two else v for k, v in ex.items() if not k.startswith("opp_") or k.startswith("opp_belief")}
    return one | ({k[4:]: v for k, v in ex.items() if k.startswith("opp_") and not k.startswith("opp_belief")} if i else {})


def config(p, side, out):
    """The engine's settings for one set: model 0 is the new bot, model 1 the old one. out: None leaves the lists of imagined
    opponents out."""
    a, b = seats(p, side)
    extra = p["extra"].get(side, {})
    mine = [x["search" if p["mode"] == "search" else "raw"] for x in (a, b)]
    for x, m in zip((a, b), mine):
        if m is None:
            raise SystemExit(f"{x['name']}'s file doesn't say what its search has on {side}: give it search_settings ({{}} for only the base)")
    ex = {"search": True, "deal_rng": True, "go_net": [str(ROOT / x["net"]) for x in (a, b)], "playout_rows": 0,
          **{k: [str(ROOT / x[k]) if x[k] else "" for x in (a, b)] for k in ("open_rule", "bottom_rule")}}
    if p["mode"] == "search":
        ex.update(s248.a8_search_keys(argparse.Namespace(rows=128, go_threads=1)))
        ex.update({f"opp_{k}": ex[k] for k in ("playout_tau", "playout_stop_z", "playout_stop_eq")})
        ex.update(playout=a["worlds"], opp_playout=b["worlds"], playout_look_tau=[0.03, 0.03], look_cache_mb=4, opp_belief=28366)
        imagined = [str(imagined_lists.pool(x)) for x in F.FORMATS[side]["imagined"]] if out else []
        if len(imagined) == 1:
            ex["opp_belief_pool"] = imagined[0]
        elif imagined:
            ex["opp_belief_pools"] = imagined
        ex.update(F.FORMATS[side]["engine"])
    add_own(ex, mine, (a["name"], b["name"]))
    ex.update(extra)
    alone = [k for k in extra if k in ZERO_COPIES and not ex.get(f"opp_{k}")]
    if alone:
        raise SystemExit(f"the plan's extra for {side} has {', '.join(alone)} without its opp_ twin, so both seats would play it")
    for i, (x, m) in enumerate(zip((a, b), mine)):
        now = seat(ex, i) | ({k: ex.get(f"opp_{k}", False) for k in TWINS} if i else {})   # a twin that isn't there is off
        bad = [k for k, v in m.items() if now.get(k, False) != v]
        if bad:
            raise SystemExit(f"the plan's extra for {side} gives {x['name']} another {', '.join(bad)} than its bot file")
    for k, v in p["change"].items():   # on top of what both bots have
        ex[k] = [v, *ex.get(k, [0, 0])[1:]]
    if p["budget"] and "playout_max_asks" in ex:   # the worlds are in seats()
        ex["playout_max_asks"] = [ex["playout_max_asks"][0] * p["budget"], ex["playout_max_asks"][1]]
    return ex


def key(p, side, ex):
    """What must match for two files to be parts of one match (speed switches, paths and the library may differ)."""
    c = {k: v for k, v in ex.items() if k not in SPEED}
    for k in ("go_net", "open_rule", "bottom_rule"):
        c[k] = [sha(f) if f else "" for f in ex[k]]
    q = p["sets"][side]
    if q["decks"] == "open" and F.FORMATS[side].get("open_lists"):   # another list is another match
        q = q | {"list_sha256": file_sha(ROOT / open_list(side))[:12]}
    crown = F.FORMATS[side].get("sealed", {}).get("lists")
    if crown:   # other crown decks are another match, for "open" too, which leaves them out
        q = q | {"crown_sha256": file_sha(ROOT / crown)[:12]}
    imagined = [F.FORMATS[x]["imagined_lists"] for x in F.FORMATS[side]["imagined"] if "imagined_lists" in F.FORMATS[x]]
    if p["mode"] == "search" and imagined:   # nor may games against other imagined decks
        q = q | {"imagined_sha256": [file_sha(ROOT / f)[:12] for f in imagined]}
    return hashlib.sha256(json.dumps([c, side, p["mode"], q], sort_keys=True).encode()).hexdigest()[:12]


def files(p):
    """Every file of the two bots, relative to the repository (for the Kaggle package)."""
    out = [*([] if p["new"] == "old" else [p["new"]]), *(p["old"][k] for k in sets_of(p))]
    for f in list(out):
        out += [r["from"] for r in (json.loads((ROOT / f).read_text()).get("rules") or {}).values() if r and "from" in r]
    for k in sets_of(p):
        for x in seats(p, k):
            out += [x[f] for f in ("net", "open_rule", "bottom_rule") if x[f]]
        crown = F.FORMATS[k].get("sealed", {})
        if "lists" in crown and p["sets"][k]["decks"] == "sealed":
            out.append(crown["lists"])
        if "lists" in crown and p["sets"][k]["decks"] == "open":   # open leaves the crown decks out (list_decks)
            out += [crown["lists"], *crown.get("retired", [])]
        if p["sets"][k]["decks"] == "open" and F.FORMATS[k].get("open_lists"):
            out.append(str(open_list(k)))
        out += [F.FORMATS[x]["imagined_lists"] for x in F.FORMATS[k]["imagined"] if "imagined_lists" in F.FORMATS[x]]
    return sorted(set(out))


def file_sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def resolved(path):
    """Everything one bot plays with on each set, for one seat, in a form that another program can be compared with."""
    b, sides = json.loads((ROOT / path).read_text()), {}
    for side in (k for k in SETS if k in b.get("search_settings", {})):   # an earlier bot may play one set only
        p = {"new": path, "old": {side: path}, "mode": "search", "opening_rules": True, "extra": {}, "change": {}, "budget": 0}
        ex, x = seat(config(p, side, None), 0), bot(path, side)
        for k in ("search", "deal_rng", "go_net", "open_rule", "bottom_rule", "go_threads", "playout_rows", *SPEED):
            ex.pop(k, None)   # files stand below; the others are the evaluator's own business and never change a move
        sides[side] = {"files": {k: {"path": x[k], "sha256": file_sha(ROOT / x[k])} if x[k] else None
                                 for k in ("net", "open_rule", "bottom_rule")},
                       "imagined_opponents": {"lists": [F.FORMATS[k].get("imagined_lists", F.FORMATS[k]["pool"]) for k in F.FORMATS[side]["imagined"]],
                                              "split": "train"},
                       "settings": dict(sorted(ex.items())), "without_search": x["raw"]}
    return {"_doc": f"Written by `match_sets.py resolve --bot {path} --write`; never edit it. What {b['name']} plays with, one seat, on each set, as the "
                    "evaluator plays it. Battlesphere must play the same. playout: imagined games an option.",
            "name": b["name"], "bot_file": path, "sets": sides}


def resolved_file(path):
    return ROOT / "organic/bots/resolved" / Path(path).name


def resolved_text(path):
    return json.dumps(resolved(path), indent=1) + "\n"


def do_resolve(a):
    path = str(a.bot.resolve().relative_to(ROOT.resolve()))
    text, f = resolved_text(path), resolved_file(path)
    if a.write:
        f.parent.mkdir(exist_ok=True)
        f.write_text(text)
    elif not f.exists() or f.read_text() != text:
        raise SystemExit(f"{f.relative_to(ROOT)} is missing or out of date: run match_sets.py resolve --bot {path} --write")
    print(f"{f.relative_to(ROOT)}: {'written' if a.write else 'up to date'}")


def do_check(a, p):
    lacks = [f for f in files(p) if not (ROOT / f).exists()]
    if lacks:
        raise SystemExit(f"missing: {lacks}")
    for k in sets_of(p):
        for f in {p["old"][k], *([] if p["new"] == "old" else [p["new"]])}:
            if resolved_file(f).exists() and json.loads(resolved_file(f).read_text())["bot_file"] == f and resolved_file(f).read_text() != resolved_text(f):
                raise SystemExit(f"{resolved_file(f)} is out of date: run match_sets.py resolve --bot {f} --write")
        for x in seats(p, k):
            real = hashlib.sha256((ROOT / x["net"]).read_bytes()).hexdigest()
            if not real.startswith(x["net_sha256"]):
                raise SystemExit(f"{x['name']}: {x['net']} is not the network its bot file names")
        print(k, "|", " v ".join(f"{x['name']} ({sha(ROOT / x['net'])}, {x['worlds']} worlds, "
                                 f"{'opening rules' if x['open_rule'] else 'no opening rules'})" for x in seats(p, k)))
        ex = config(p, k, a.out)
        check_lib(ex)
        check_loads(k, p["sets"][k]["decks"], ex)
        if p["sets"][k]["decks"] == "sealed" and "lists" in F.FORMATS[k]["sealed"]:
            check_sealed(k)
        if p["mode"] == "search":
            check_imagined(k)
            check_tables(k, p["sets"][k]["decks"], ex)
    print("rule:", ALL_RULES.get(p["rule"], "not set"))


def check_sealed(side):
    """Every sealed deck must be one the engine deals: a refused one means a card is still missing or faulty."""
    from deck_lists import refused
    ds = eval_decks(side, "sealed")
    bad = refused(ds, [(i, i) for i in range(len(ds))])
    if bad:
        raise SystemExit(f"{side}: the engine refuses {len(bad)} of the {len(ds)} sealed decks, such as {ds[min(bad)].stem}: finish their cards first")
    print(f"{side}: all {len(ds)} sealed decks deal")


def check_loads(side, decks, ex):
    """The engine takes both networks and the settings: it refuses a network made for another card list."""
    from env import OPP_SELF, Env
    ds = eval_decks(side, decks)
    Env(ds[:2], batch=1 + ex["playout_rows"], opp=OPP_SELF, deals=[(0, 1, 1, 0)], max_decisions=4000, mulligans=2, extra=ex).close()
    print(f"{side}: the engine loads both networks")


def check_imagined(side):
    """Every deck of the lists search imagines from must be one the engine deals: it leaves the others out in silence."""
    from deck_lists import refused
    for x in F.FORMATS[side]["imagined"]:
        if not imagined_lists.path(x):
            continue
        d = imagined_lists.pool(x).parent / "decks"
        ds = [d / f"{r['deck']}.json" for r in imagined_lists.read(x)]
        bad = refused(ds, [(i, i) for i in range(len(ds))])
        if bad:
            raise SystemExit(f"{x}: the engine refuses {len(bad)} of the {len(ds)} imagined decks: it is older than the list, use one that plays every card")
        print(f"{x}: all {len(ds)} imagined decks deal")


def check_tables(side, decks, ex):
    """Every deck must also deal in one card table with the whole imagined list, as it does in the match. A list can pass
    check_imagined, deck by deck, and still stop every game: one Disruptor Flute did on 30 Dec 2026 (experiment 397)."""
    from env import OPP_SELF, Env
    ds, why, n, bad = eval_decks(side, decks), {}, 50, 0
    ds = ds[::-(-len(ds) // 500)]   # about 25 s for 500 decks
    for lo in range(0, len(ds), n):
        part = ds[lo:lo + n]
        env = Env(part, batch=len(part), opp=OPP_SELF, mulligans=2, deals=[(k, k, lo + k + 1, 0) for k in range(len(part))],
                  extra={k: v for k, v in ex.items() if k.startswith("opp_belief")})
        obs = env.reset()
        ok = {int(d) for d in obs["deal"][obs["active"] > 0]} | {int(d) for d in obs["end_deal"][obs["end_game"] >= 0]}
        for k, v in json.loads(env.stats().get("CutWhy") or "{}").items():
            why[k] = why.get(k, 0) + v
        env.close()
        bad += len(part) - len(ok)
    # crown decks all have to deal; elsewhere a pair has two decks, so half the share that the reader lets pass
    if bad > (0 if decks == "sealed" else MAX_REFUSED / 2 * len(ds)):
        raise SystemExit(f"{side}: the engine refuses {bad} of the {len(ds)} decks beside the whole imagined list: {max(why, key=why.get, default='no reason given')}")
    print(f"{side}: {len(ds) - bad} of {len(ds)} decks deal beside the whole imagined list")


def check_lib(ex):
    s248.check_lib()
    lib = Path(os.environ["ORGANIC_LIB"]).read_bytes()
    # a setting by its JSON tag: older libraries have the bare name sac_mana too, inside other words
    lacks = [k for k in ex if k not in ("search", "go_net") and f'json:"{k}"'.encode() not in lib]
    lacks += [k for k in ("PoSeatNanos",) if k.encode() not in lib]
    if lacks:
        raise SystemExit(f"{os.environ['ORGANIC_LIB']} lacks {lacks}")   # an unknown key would be ignored in silence
    need_vec()


# ---------------------------------------------------------------- playing

def play_pairs(decks, deals, ex, trace):
    """Plays whole pairs -> one record a pair. A refused pair has no score. Totals the engine counts for all games
    together (time, crashes) are on the first record."""
    trace.unlink(missing_ok=True)
    sc, st = s248.play_chunk(decks, deals, {**ex, "move_trace": str(trace)}, 256)
    stopped = s248.stopped_games(trace, st, sc)
    trace.unlink(missing_ok=True)
    bad, cut, rows = set(stopped) | set(st["cut_deals"]), set(st["cut_deals"]), []
    for g in range(0, len(deals), 2):
        here = [x for x in (g, g + 1) if x in sc]
        whole = len(here) == 2
        rows.append({"score": (sc[g] + sc[g + 1]) / 2 if whole else None, "games": len(here),
                     "stopped": sorted(stopped[x] for x in here if x in stopped), "cut": sum(x in cut for x in here),
                     "worst": sum(0.0 if x in bad else sc[x] for x in here) / 2 if whole else None, "panics": 0})
    rows[0].update(panics=st.get("Panics", 0), PoSeatNanos=list(st["PoSeatNanos"]), PoSeatDecisions=list(st["PoSeatDecisions"]))
    return rows


def do_play(a, p):
    if p["rule"] is None and p.get("deciding", True):
        raise SystemExit('the plan has no rule: set "rule" before the first game, or "deciding": false if it decides nothing')
    q = p["sets"][a.set]
    ds = eval_decks(a.set, q["decks"])
    deals = paired_deals(q["pairs"], len(ds), q["seed"])
    ex = config(p, a.set, a.out)
    check_lib(ex)
    if q["decks"] == "sealed" and "lists" in F.FORMATS[a.set]["sealed"]:
        check_sealed(a.set)   # here, with the engine that plays: nothing else is sure to run before the games
    if p["mode"] == "search":
        check_imagined(a.set)
        check_tables(a.set, q["decks"], ex)
    d = a.out / "s" / a.set
    d.mkdir(parents=True, exist_ok=True)
    to = min(a.to or q["pairs"], q["pairs"])
    f, k0 = d / f"p_{a.from_:06d}_{to:06d}.jsonl", key(p, a.set, ex)
    old = rows_of(f)
    if any(r["key"] != k0 for r in old):
        raise SystemExit(f"{f} holds pairs of another match")
    done = {r["pair"]: r for r in old}
    todo = [k for k in range(a.from_, to) if k not in done]
    # with search one pair a thread, each its own engine; without, many pairs share one engine, which fills the cores
    step, workers = (1, a.workers) if p["mode"] == "search" else (RAW_CHUNK, 1)
    chunks = [todo[i:i + step] for i in range(0, len(todo), step)]
    print(json.dumps({"set": a.set, "key": k0, "nets": [sha(x) for x in ex["go_net"]], "pairs": [a.from_, to], "decks": len(ds)}), flush=True)
    t0, late, said = time.time(), False, 0

    def one(ks):
        if time.time() - t0 > a.hours * 3600:
            return None
        t = time.time()
        return ks, play_pairs(ds, [x for k in ks for x in deals[2 * k:2 * k + 2]], ex, d / f"trace_{ks[0]:06d}.jsonl"), time.time() - t

    with ThreadPoolExecutor(workers) as pool, f.open("a") as fh:
        if fh.tell():
            fh.write("\n")   # a line cut off by a kill ends here
        for x in as_completed([pool.submit(one, c) for c in chunks]):
            if x.result() is None:
                late = True
                continue
            ks, rs, s = x.result()
            for k, r in zip(ks, rs):
                done[k] = r
                fh.write(json.dumps({"pair": k, "key": k0, "s": round(s / len(ks), 2), **r}) + "\n")
            fh.flush()
            crashed = sum(r["panics"] for r in done.values())
            if len(done) - said >= (10 if step == 1 else 1000) or len(done) == to - a.from_:
                said = len(done)   # the score is not shown: it is read at the looks only
                print(f"PROGRESS pairs={len(done)}/{to - a.from_} crashes={crashed} wall_h={(time.time() - t0) / 3600:.2f} "
                      f"cores={s248.cpu() / max(time.time() - t0, 1e-9):.2f}", flush=True)
            if crashed > max(3, 0.04 * len(done)):   # 2% of games: a broken engine
                pool.shutdown(wait=False, cancel_futures=True)
                raise SystemExit(f"{crashed} crashes in {len(done)} pairs")
    if late:
        print(json.dumps({"stop": "hours", "pairs": len(done)}), flush=True)
        sys.exit(3)


# ---------------------------------------------------------------- reading

def summary(rows, z, max_slower=None):
    """One set. rows: one record a pair tried, in pair order."""
    left = [r for r in rows if r["score"] is not None and not r["stopped"]]
    games = sum(r["games"] for r in rows)
    s = {"tried": len(rows), **score([r["score"] for r in left], z), "refused": sum(r["score"] is None for r in rows),
         "stopped_games": sum(len(r["stopped"]) for r in rows), "crashes": sum(r["panics"] for r in rows),
         "cut": sum(r["cut"] for r in rows), "games": games}
    t = seat_times(rows)
    s["time"] = t and {"pairs": t["pairs"], "new_ms": t["new_ms"], "old_ms": t["a8_ms"], "ratio": t["ratio"], "ratio95": t["ratio95"]}
    w = score([r["worst"] for r in rows if r["worst"] is not None], z)
    s["worst"] = {k: w[k] for k in ("score", "se")}   # every stopped, crashed or over-long game lost by the new bot
    s["no_verdict"] = [why for bad, why in (
        (s["crashes"] > max(1, MAX_CRASH * games), f"{s['crashes']} crashes in {games} games"),
        (s["stopped_games"] > max(1, MAX_STOP * games), f"{s['stopped_games']} stopped games in {games}"),
        (s["refused"] > MAX_REFUSED * len(rows), f"{s['refused']} of {len(rows)} pairs refused")) if bad]
    s["too_slow"] = bool(max_slower and s["time"] and s["time"]["ratio"] > max_slower)
    return s


def average(q):
    """The sets weigh the same, whatever number of their pairs could be played."""
    return {"score": sum(x["score"] for x in q.values()) / len(q), "se": math.hypot(*(x["se"] for x in q.values())) / len(q)}


def side_of(m, se, z):
    return "win" if m - z * se > 0.5 else "loss" if m + z * se < 0.5 else None


def promote(q, z, max_loss, max_pooled, legacy, last):
    """The searched check before a promotion: better on the sets it is meant for, and no worse on the earlier ones taken
    together, so that eight sets need no eight separate results. An earlier set that is clearly worse on its own still fails."""
    target = {k: v for k, v in q.items() if k not in legacy}
    t, old = average(target), average({k: q[k] for k in legacy})
    if t["score"] + z * t["se"] < 0.5 or old["score"] + z * old["se"] < 0.5 - max_pooled / 100 \
            or any(v["score"] + z * v["se"] < 0.5 - max_loss / 100 for v in q.values()):
        return "loss"
    if t["score"] - z * t["se"] > 0.5 and old["score"] - z * old["se"] > 0.5 - max_pooled / 100 \
            and all(v["score"] - z * v["se"] > 0.5 - max_loss / 100 for v in target.values()):
        return "win"
    return "inconclusive" if last else "stop: no gain" if t["score"] < 0.5 else "play on"


def decide(q, rule, z, max_loss, last, settled=None, max_avg=None, legacy=(), max_pooled=None):
    """q: set -> {score, se}. Returns the verdict and each set's. `last`: no more pairs are coming. settled: "separate"'s
    verdicts from the look before, which stand whatever later pairs say."""
    each = {k: side_of(q[k]["score"], q[k]["se"], z) for k in q}
    if rule == "promote":
        return promote(q, z, max_loss, max_pooled, legacy, last), each
    if rule == "separate":
        # a set that is behind at an early look stops counting as open: more pairs would not be worth it
        each = {k: (settled or {}).get(k) or v or ("inconclusive" if last else "stop: no gain" if q[k]["score"] < 0.5 else None) for k, v in each.items()}
        if None in each.values():
            return "play on", each
        return " and ".join(f"{k}: {each[k]}" for k in q), each
    if rule == "no_worse":   # q against 50% less the allowed loss; an early end only for a pass, a fail or no hope of a pass
        m = average(q)
        top, low = m["score"] + z * m["se"], m["score"] - z * m["se"]
        if top < 0.5 - max_avg / 100 or any(q[k]["score"] + z * q[k]["se"] < 0.5 - max_loss / 100 for k in q):
            return "loss", each
        if low > 0.5 - max_avg / 100 and all(q[k]["score"] - z * q[k]["se"] > 0.5 - max_loss / 100 for k in q):
            return "win", each
        return "inconclusive" if last else "stop: likely too weak" if m["score"] < 0.5 - max_avg / 100 else "play on", each
    if rule == "both":
        v = "win" if set(each.values()) == {"win"} else "loss" if "loss" in each.values() else None
        behind = any(q[k]["score"] < 0.5 for k in q)
    else:
        m = average(q)
        v = side_of(m["score"], m["se"], z)
        open_loss = [k for k in q if q[k]["score"] - z * q[k]["se"] <= 0.5 - max_loss / 100]
        if v == "win" and open_loss:   # better on average, but one set may have lost too much
            v = f"better on average, but a loss over {max_loss} points is not ruled out on {' and '.join(open_loss)}" if last else None
        behind = m["score"] < 0.5
    return v or ("inconclusive" if last else "stop: no gain" if behind else "play on"), each


def judge(by, p, look):
    """by: set -> pair -> record. Every look up to `look` is read in order, each on its own first pairs."""
    res, settled = {"rule": p["rule"], "looks": [], "verdict": "play on"}, {}
    for n, z in p["looks"]:
        if n > look:
            break
        sides = sets_of(p)
        rows = {k: [by[k][i] for i in range(pairs_at(p, k, n)) if i in by[k]] for k in sides}
        short = {k: len(v) for k, v in rows.items() if len(v) < MIN_THERE * pairs_at(p, k, n)}
        if short:
            raise SystemExit(f"not enough of the first {n} pairs: {short}")
        q = {k: summary(rows[k], z, p["max_slower"] if p["mode"] == "search" else None) for k in sides}
        last, m = n == p["looks"][-1][0], average(q)
        out = {}
        for r in (PROMOTE if p["rule"] == "promote" else (*RULES, *(NO_WORSE if p["rule"] == "no_worse" else ()))):
            before = dict(settled)
            more = (p.get("max_loss_average"), legacy_of(p), p.get("max_loss_pooled"))
            v, each = decide(q, r, z, p["max_loss"], last, before, *more)
            w, worst = decide({k: q[k]["worst"] for k in sides}, r, z, p["max_loss"], last, before, *more)
            if v == "win" != w or r == "separate" and any(each[k] == "win" != worst[k] for k in sides):
                v = "no verdict: the win doesn't hold if every stopped or crashed game is a loss"
            if r == "separate":
                settled = each
            out[r] = v
        why = [f"{k}: {x}" for k in sides for x in q[k]["no_verdict"]]
        v = "no verdict: " + "; ".join(why) if why else out[p["rule"]] if p["rule"] else "play on" if not last else "no rule set"
        slow = [k for k in sides if q[k]["too_slow"]]
        if "win" in v and slow:
            what = "it saves too little to be worth a change" if p["rule"] == "no_worse" else "fewer worlds and a rematch first"
            v += f", but the new bot is over {p['max_slower']}x the old one's time on {' and '.join(slow)}: {what}"
        res["looks"].append({"pairs": n, "z": z, **q, "average": {"score": round(m["score"], 5), "ci95": round(z * m["se"], 5)},
                             "under_each_rule": out, "verdict": v})
        res["verdict"] = v
        if v != "play on":
            break
    return res


def ranges(q, z):
    """The 95% range, and the one the rule decides on. (In a result file `ci95` is the second: z standard errors.)"""
    return f"{q['score']:.4f} +- {1.96 * q['ci95'] / z:.4f} (+- {q['ci95']:.4f})"


def show(res, p):
    for x in res["looks"]:
        print(f"{p['name']}: {x['pairs']:,} pairs a set. +- is the 95% range; in brackets the wider one the rule decides on ({x['z']} standard errors)")
        for k in sets_of(p):
            q = x[k]
            t = f", {q['time']['ratio']}x the old bot's time" if q["time"] else ""
            print(f"  {k.upper():8}{ranges(q, x['z'])}  {q['sweep_split_loss']}  refused {q['refused']}, "
                  f"stopped {q['stopped_games']}, crashed {q['crashes']}{t}")
        print(f"  {'average':8}{ranges(x['average'], x['z'])}")
        for r, v in x["under_each_rule"].items():
            print(f"  {'->' if r == p['rule'] else '  '} {r}: {v}")
    print(f"verdict ({p['rule'] or 'no rule set'}): {res['verdict']}", flush=True)


def gather(out, side):
    by, keys = {}, set()
    for f in sorted(out.rglob(f"s/{side}/p_*.jsonl")):
        for r in rows_of(f):
            keys.add(r["key"])
            if by.setdefault(r["pair"], r)["score"] != r["score"]:
                print(f"{side} pair {r['pair']}: two machines, two scores; first kept", flush=True)
    if len(keys) > 1:
        raise SystemExit(f"{len(keys)} different matches under {out} for {side}")
    return by


def do_read(a, p):
    look = a.look or p["looks"][-1][0]
    if look not in [n for n, _ in p["looks"]]:
        raise SystemExit(f"--look must be one of the plan's {[n for n, _ in p['looks']]}")
    by = {k: gather(a.out, k) for k in sets_of(p)}
    res = {"plan": p, **judge(by, p, look)}
    res["slices"] = by_slice(p, by, res["looks"][-1]["pairs"])
    (a.out / f"result_{look}.json").write_text(json.dumps(res, indent=1))
    show(res, p)
    slices.show(res["slices"])
    if res["verdict"] != "play on" and look < p["looks"][-1][0]:
        raise SystemExit(f"match over at this look: {res['verdict']}")


def by_slice(p, by, n):
    """The score by the colours and the speed of the two decks of each pair, up to the look of n pairs. For looking into a
    result, never part of a verdict. A set whose decks can't be read here says why instead: a verdict never waits for it."""
    out = {}
    for k in sets_of(p):
        try:
            q = p["sets"][k]
            if q.get("slices") is False:   # 319b's Foundations games: played on other decks than this code deals "open" from
                out[k] = {"skipped": "not read: these games were played by an older package, on other decks"}
                continue
            ds = eval_decks(k, q["decks"])
            deals = paired_deals(q["pairs"], len(ds), q["seed"])
            rows = [(by[k][i]["score"], ds[deals[2 * i][0]], ds[deals[2 * i][1]]) for i in range(pairs_at(p, k, n))
                    if i in by[k] and by[k][i]["score"] is not None and not by[k][i]["stopped"]]
            out[k] = slices.cut(k, ds, rows)
        except (OSError, KeyError, ValueError, IndexError, SystemExit) as e:
            out[k] = {"skipped": f"{type(e).__name__}: {e}"}
    return out


# ---------------------------------------------------------------- sizing and jobs

def chance(p, gain, rule, sd=None, n=20000, seed=1):
    """(chance of a win, chance that it comes at the first look) for true gains in points {set: gain}, from simulated
    matches. sd: the spread of a pair's score for each of the plan's sets; the registry's "spread" (0.25: 305; 0.262: 298
    and 301) unless given."""
    sides = sets_of(p)
    sd = sd or [F.FORMATS[k]["spread"] for k in sides]
    rng = np.random.default_rng(seed)
    tot, done, won, first = {k: np.zeros(n) for k in sides}, {k: 0 for k in sides}, 0, 0
    live, settled = np.ones(n, bool), [None] * n
    for i, (pairs, z) in enumerate(p["looks"]):
        now = {k: pairs_at(p, k, pairs) for k in sides}
        for k, s in zip(sides, sd):
            d = now[k] - done[k]
            tot[k] += rng.normal(gain[k] / 100 * d, s * math.sqrt(d), n)
        done = now
        last = i == len(p["looks"]) - 1
        for j in np.nonzero(live)[0]:
            q = {k: {"score": 0.5 + tot[k][j] / now[k], "se": s / math.sqrt(now[k])} for k, s in zip(sides, sd)}
            v, each = decide(q, rule, z, p["max_loss"], last, settled[j], p.get("max_loss_average"), legacy_of(p), p.get("max_loss_pooled"))
            if rule == "separate":
                settled[j] = each
            if v != "play on":
                live[j] = False
                w = v == "win" if rule != "separate" else "win" in v
                won += w
                first += w and i == 0
    return won / n, first / n


def do_power(a, p):
    sides = sets_of(p)
    if p["rule"] == "promote" or len(sides) != 2:
        rule = p["rule"] or "average"
        print(f"true gain in points on the target sets, loss on the legacy sets: chance of a {'pass' if rule == 'promote' else 'win'} under {rule}")
        for g, old in ((0, 0), (1, 0), (2, 0), (3, 0), (2, -1), (3, -2)):
            gain = {k: old if k in legacy_of(p) else g for k in sides}
            print(f"  {g:+.1f}, {old:+.1f}: {chance(p, gain, rule, n=4000)[0]:.0%}", flush=True)
        return
    if p["rule"] == "no_worse":   # two bots that seldom part have a narrower spread; exp 191's caps of 64 and 144 had 0.171
        print("true loss in points on both sets: chance of a pass, and of one at the first look, for three spreads of a pair's score")
        for g in (0, 0.25, 0.5, 0.75, 1, 1.5, 2):
            print(f"  {g:.2f}: " + ", ".join("spread {}: {:.0%} ({:.0%})".format(s, *chance(p, {k: -g for k in sides}, "no_worse", (s, s), 4000))
                                            for s in (0.12, 0.17, 0.25)), flush=True)
        return
    print("true gain in points (FDN, MH3): chance of a win under each rule (separate: at least one crown)")
    for g in ((0, 0), (1, 1), (1.5, 1.5), (2, 2), (3, 3), (0, 3), (-1, 3), (-2, 4)):
        print(f"  {g[0]:+.1f}, {g[1]:+.1f}: " + ", ".join(
            f"{r} {chance(p, dict(zip(sides, g)), r, n=4000)[0]:.0%}" for r in RULES), flush=True)


def do_jobs(a, p):
    """exp 311's shape: a package, Kaggle CPU blocks by look, a read after each. A look that ends the match fails, which
    skips the blocks behind it. All held: approved false. --submit: as a job file for tools/queue submit, ready to run."""
    n, exp, run = p["name"], a.exp_id, f"organic/runs/{p['name']}"
    slug = "mtg-rl-box-" + re.sub(r"[^a-z0-9]+", "-", n.lower())
    base = {"exp_id": exp, "approved": False, "exclusive": False, "acquire_lock": False, "use_run_logged": False}
    first = {v: k for k, v in WIDENED.items()}
    old = {Path(first.get(p["old"][k], p["old"][k])).stem for k in SETS}
    in_use = {v.get("bot") for v in json.loads((ROOT / "organic/bots/current.json").read_text()).values() if isinstance(v, dict)}
    if len(old) == 1 and old <= in_use:            # a match against today's bot is held if another bot takes its place
        base["target_bot"] = old.pop()
    env = {"PLAN": a.plan_rel}

    def local(jid, stage, dep, cmd, more, cap, desc):
        return {**base, "id": f"{n}-{jid}", "stage": jid, "resource": "local-light", "depends_on": dep, "wall_cap_h": cap, "cores": 0.5,
                "mem_gb": 1, "speedcheck": False, "env": {**env, **more}, "command": ["bash", "organic/run_sets.sh", cmd],
                "log_path": f"{run}/queue_{jid}.log", "description": f"{n}: {desc}"}
    jobs, dep, lo = [local("box", "box", [], "box", {"DS_SLUG": slug, "ENGINE": a.engine}, 1, "Kaggle package: engine, both sets' decks, the bots.")], [f"{n}-box"], 0
    for i, (hi, _) in enumerate(p["looks"]):
        ids = []
        for k in sets_of(p):
            end = pairs_at(p, k, hi)
            for c in range(pairs_at(p, k, lo), end, a.block):
                e = min(c + a.block, end)
                ids.append(f"{n}-{k}-{c}")
                jobs.append({**base, "id": ids[-1], "stage": f"{k}-{c}", "resource": "kaggle-cpu", "depends_on": dep, "wall_cap_h": 24,
                             "stall_min": 60, "env": {"DS_SLUG": slug}, "log_path": f"{run}/queue_{k}_{c}.log",
                             "description": f"{n}: {k.upper()}, pairs {c}-{e} of {p['sets'][k]['pairs']}.",
                             "kaggle": {"mode": "command", "slug_prefix": f"mtg-rl-{slug[11:]}-{k}-{c}", "shards": 5, "total_pairs": e - c,
                                        "hours": 9.5, "seed": p["sets"][k]["seed"], "out_dir": f"{run}/kaggle", "extra_env": {
                                            "RUN_CMD": "bash organic/run_sets.sh play", "RUN_OUT": run,
                                            "RUN_ENV": f"PLAN={a.plan_rel} SET={k} PAIRS={c}-{e} HOURS=9.0", "RUN_COPY_MIN": "20"}}})
        last = i == len(p["looks"]) - 1
        jobs.append(local(f"read-{hi}", "read", ids, "read", {"LOOK": str(hi)}, 0.1,
                          f"both sets after {hi} pairs each" + (": the verdict." if last else "; fails (and skips the rest) if the match is over.")))
        dep, lo = [jobs[-1]["id"]], hi
    print(json.dumps(submission(a, p, jobs, slug) if a.submit else {"jobs": jobs}, indent=1))


def submission(a, p, jobs, slug):
    """The same jobs in the form other threads may submit (organic/expq/AUTOPILOT.md): the package is packed by one job and
    uploaded by the queue itself, every read says which planned look it is, and the package names the files git doesn't hold."""
    n, run = p["name"], f"organic/runs/{p['name']}"
    held = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    held = {*held, a.plan_rel}
    want = [f"{a.engine}{x}" for x in (".tgz", ".sha256", ".rev")] + files(p) + ["organic/runs/280-searched-anchors/crown_decks.tsv",
            "organic/runs/209-lookahead-anatomy/rule.json", *(str(Path(F.FORMATS[k]["pool"]).parent) for k in reversed(SETS))]
    for j in jobs:
        j["results"] = run
        for k in ("approved", "acquire_lock", "use_run_logged", "speedcheck"):
            j.pop(k, None)
        if "LOOK" in j["env"]:
            j["look"] = {"at": int(j["env"]["LOOK"]), "result": f"{run}/result_{j['env']['LOOK']}.json", "plan": a.plan_rel}
    box = jobs[0]
    up = {k: box[k] for k in ("exp_id", "exclusive", "resource", "cores", "mem_gb", "results")}
    up |= {"target_bot": box["target_bot"]} if "target_bot" in box else {}
    up |= {"id": box["id"], "stage": "upload", "depends_on": [f"{n}-pack"], "wall_cap_h": 1, "log_path": box["log_path"],
           "description": f"{n}: the queue uploads the package.", "upload": {"slug": slug, "box": f"{run}/box.tar.gz", "libs": f"{run}/box_libs"}}
    box |= {"id": f"{n}-pack", "stage": "pack", "command": ["bash", "organic/run_sets.sh", "pack"], "log_path": f"{run}/queue_pack.log",
            "needs": [{"path": f, "sha256": "?"} for f in dict.fromkeys(map(str, want)) if f not in held]}
    box["env"].pop("DS_SLUG")
    return {"thread": a.thread, "title": a.title, "commit": "", "jobs": [box, up, *jobs[1:]]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["check", "files", "sets", "play", "read", "power", "jobs", "resolve"])
    ap.add_argument("--plan", type=Path, help="needed for everything but resolve")
    ap.add_argument("--bot", type=Path, help="resolve: the bot file")
    ap.add_argument("--write", action="store_true", help="resolve: write the file")
    ap.add_argument("--out", type=Path, help="default organic/runs/<plan's name>")
    ap.add_argument("--set", choices=SETS, default="fdn")
    ap.add_argument("--from", dest="from_", type=int, default=0)
    ap.add_argument("--to", type=int, default=0)
    ap.add_argument("--workers", type=int, default=int(float(os.environ.get("CORES", "4"))))
    ap.add_argument("--hours", type=float, default=9.0)
    ap.add_argument("--look", type=int, default=0)
    ap.add_argument("--exp-id", default="", help="jobs: the registered experiment")
    ap.add_argument("--engine", default="", help="jobs: engine package, path without .tgz")
    ap.add_argument("--block", type=int, default=500, help="jobs: pairs a Kaggle job")
    ap.add_argument("--submit", action="store_true", help="jobs: as a job file for tools/queue submit")
    ap.add_argument("--thread", default="", help="jobs --submit: the thread that owns the match (cmsg_...)")
    ap.add_argument("--title", default="", help="jobs --submit: that thread's title")
    a = ap.parse_args()
    if a.mode == "resolve":
        if not a.bot:
            ap.error("resolve needs --bot")
        return do_resolve(a)
    if not a.plan:
        ap.error("--plan is needed")
    p = load(a.plan)
    a.plan_rel = str(a.plan.resolve().relative_to(ROOT)) if a.plan.resolve().is_relative_to(ROOT) else str(a.plan)
    a.out = (a.out or ROOT / "organic/runs" / p["name"]).resolve()
    if a.mode in ("check", "play", "read"):
        a.out.mkdir(parents=True, exist_ok=True)
    if a.mode == "files":
        print("\n".join(files(p)))
    elif a.mode == "sets":
        print("\n".join(sets_of(p)))
    else:
        {"check": do_check, "play": do_play, "read": do_read, "power": do_power, "jobs": do_jobs}[a.mode](a, p)


if __name__ == "__main__":
    main()
