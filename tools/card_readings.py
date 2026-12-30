#!/usr/bin/env python3
"""Check a Forge script against two independent readings of the card's printed text, before coding it.

    python3 tools/card_readings.py PATH_TO_GORGE CARD [CARD ...]

The readings are the two datasets the engine already pins: oracle-grammar (engine/cardc/OGRAM.lock) and mtgish
(engine/cardc/MTGISH.lock), fetched with `make ogram-fetch mtgish-fetch`. Four kinds of upstream script error are looked
for, each one that has cost a repair or that a review named:

  owner          both readings say "your graveyard" (or your library) and a script filter lets any player's card through
  trigger-zone   a zone-change trigger in the script with a zone neither reading mentions
  count          the script asks for exactly N where neither reading compares for equality (EQ1 for "one or more")
  emerge         the script's emerge is restricted differently from the reading's ("emerge from artifact")

A finding means "read the card text and the script again", not "the script is wrong". A card a reader has no reading for
is said to be unchecked by that reader, never passed.
"""
import argparse
import gzip
import json
import os
import re
import subprocess
import sys
from pathlib import Path

READERS = ("oracle-grammar", "mtgish")
# a filter alternative is already limited to one player's cards if it says so
OWNED = re.compile(r"\b(YouOwn|YouCtrl|OppOwn|OppCtrl|ControlledBy|OwnedBy|TargetedPlayer|Remembered|ChosenCard|TriggeredCard)")
ZONES = ("Graveyard", "Library", "Hand", "Exile")


class ReadingsError(Exception):
    pass


def walk(x):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from walk(v)
    elif isinstance(x, list):
        for v in x:
            yield from walk(v)


def strings(x):
    for node in walk(x):
        for v in node.values():
            if isinstance(v, str):
                yield v


# ---- loading ---------------------------------------------------------------

def pins(gorge):
    """(mtgish ref, oracle-grammar tag) as cardc.mk pins them."""
    mk = (Path(gorge) / "cardc.mk").read_text()
    out = []
    for name in ("MTGISH_REF", "OGRAM_TAG"):
        m = re.search(rf"^{name}\s*\?=\s*(\S+)", mk, re.M)
        if not m:
            raise ReadingsError(f"no {name} in {gorge}/cardc.mk")
        out.append(os.environ.get(name) or m[1])
    return out


def data_files(gorge, fetch=True):
    ref, tag = pins(gorge)
    cards = Path(gorge) / ".cards"
    files = (cards / "ogram" / tag / "faces.jsonl.gz", cards / "mtgish" / ref / "mtgish.lines.json")
    if fetch and not all(f.is_file() for f in files):
        r = subprocess.run(["make", "ogram-fetch", "mtgish-fetch"], cwd=gorge, capture_output=True, text=True)
        if r.returncode:
            raise ReadingsError(f"make ogram-fetch mtgish-fetch failed: {(r.stderr or r.stdout).strip()[-400:]}")
    missing = [str(f) for f in files if not f.is_file()]
    if missing:
        raise ReadingsError(f"missing parser data (make ogram-fetch mtgish-fetch in {gorge}): {', '.join(missing)}")
    return files


def load(gorge, names, fetch=True):
    """{reader: {card name: reading}} for the names asked for; either face of a two-faced card finds its own face."""
    faces, lines = data_files(gorge, fetch)
    want = set(names) | {part for n in names for part in n.split(" // ")}
    out = {r: {} for r in READERS}
    with gzip.open(faces, "rt") as f:
        for line in f:
            row = json.loads(line)
            if row.get("name") in want and row.get("readings"):
                out["oracle-grammar"][row["name"]] = [r["card"].get("abilities", []) for r in row["readings"]]
    with open(lines) as f:
        for line in f:
            row = json.loads(line)
            for face in walk(row):    # a two-faced or split card nests its faces
                if face.get("Name") in want and ("Rules" in face or "Typeline" in face):
                    out["mtgish"][face["Name"]] = face.get("Rules", [])
    return out


# ---- what each source says -------------------------------------------------

def your_zones(reader, reading):
    """Zones the reading limits to "your"."""
    found = set()
    for node in walk(reading):
        if reader == "oracle-grammar":
            who = node.get("players")
            if node.get("zone") in ZONES and isinstance(who, dict) and "AbilityController" in json.dumps(who) \
                    and "Opponent" not in json.dumps(who):
                found.add(node["zone"])
        else:
            for key, v in node.items():
                if key.startswith("_") and isinstance(v, str) and "Player" in v:
                    zone = next((z for z in ZONES if z in v), None)
                    if zone and '"_Player": "You"' in json.dumps(node.get("args")):
                        found.add(zone)
    return found


def mentions_zone(reader, reading, zone):
    words = {zone}
    if zone == "Graveyard":
        words |= {"Dies", "Died", "Dead"}
    return any(w in s for s in strings(reading) for w in words) or any(
        w in k for node in walk(reading) for k in node for w in words)


def compares_equal(reader, reading):
    if reader == "oracle-grammar":
        return any(s == "Equal" for s in strings(reading)) or '"Exactly"' in json.dumps(
            [n for n in walk(reading) if n.get("kind") in ("Compare", "Comparison")])
    return any(s == "EqualTo" or s.startswith("Exactly") for s in strings(reading))


def emerge_from(reader, reading):
    """The kinds of permanent emerge may sacrifice: {"Creature"} for plain emerge, None for no emerge at all."""
    found = set()
    if reader == "mtgish":
        for node in walk(reading):
            m = re.match(r"Emerge(?:From(\w+))?$", str(node.get("_Rule", "")))
            if m:
                found.add(m[1] or "Creature")
    else:
        for node in walk(reading):
            args = node.get("args")
            kind = node.get("kind")
            kw = args.get("kind") if kind == "Keyword" and isinstance(args, dict) else kind
            if isinstance(kw, str) and kw.startswith("Emerge"):
                quality = sorted({s for s in strings(node) if s in ("Artifact", "Planeswalker", "Enchantment", "Land")})
                found.update(quality or ["Creature"])
    return found or None


def script_lines(script):
    return [ln for ln in script.splitlines() if ln[:2] in ("T:", "S:", "A:", "R:", "K:") or ln.startswith("SVar:")]


def params(line):
    body = line.split(":", 2)[2] if line.startswith("SVar:") and line.count(":") >= 2 else line.split(":", 1)[-1]
    out = {}
    for part in body.split("|"):
        k, sep, v = part.partition("$")
        if sep:
            out[k.strip()] = v.strip()
    return out


def unowned(line):
    """(zone, filter) if the line picks cards out of a player's zone with a filter that lets anyone's through."""
    p = params(line)
    zone = next((p[k] for k in ("Origin", "TgtZone") if p.get(k) in ("Graveyard", "Library")), None)
    if not zone or p.get("Defined") or p.get("DefinedPlayer") or p.get("TargetsWithDefinedController"):
        return None
    for key in ("ValidTgts", "ValidCard", "ValidCards"):
        if key in p and any(not OWNED.search(alt) for alt in p[key].split(",")):
            return zone, f"{key}$ {p[key]}"
    return None


def check_script(script, readings):
    """[(rule, message)] where the script and every reading that has the card disagree. readings = {reader: reading}."""
    if not readings:
        return []
    out = []
    lines = script_lines(script)
    said = " and ".join(sorted(readings))

    for line in lines:
        hit = unowned(line)
        if hit and all(hit[0] in your_zones(r, x) for r, x in readings.items()):
            out.append(("owner", f"{said} say \"your {hit[0].lower()}\"; the script's {hit[1]} also takes another player's card"))

    zones = set()
    for line in lines:
        p = params(line)
        if p.get("Mode") in ("ChangesZone", "ChangesZoneAll"):
            zones |= {z for k in ("Origin", "Destination") for z in re.split(r"\s*,\s*", p.get(k, "")) if z in ZONES}
    for z in sorted(zones):
        if not any(mentions_zone(r, x, z) for r, x in readings.items()):
            out.append(("trigger-zone", f"the script triggers on a zone change with {z.lower()}, which {said} never mention"))

    for line in lines:
        p = params(line)
        for key in ("ConditionCompare", "SVarCompare", "PresentCompare", "RepeatSVarCompare"):
            if re.match(r"EQ[1-9]", p.get(key, "")) and not any(compares_equal(r, x) for r, x in readings.items()):
                out.append(("count", f"the script asks for exactly {p[key][2:]} ({key}$ {p[key]}); {said} compare for no equality, "
                                     "so the card may say \"a\" or \"N or more\""))

    m = re.search(r"(?m)^K:Emerge:[^:\n]*(?::(\S+))?\s*$", script)
    ours = {(m[1] or "Creature").split(".")[0]} if m else None
    theirs = {r: emerge_from(r, x) for r, x in readings.items()}
    if ours or any(theirs.values()):
        for r, got in theirs.items():
            if got != ours:
                out.append(("emerge", f"emerge: the script sacrifices {', '.join(sorted(ours or [])) or 'nothing (no emerge)'}; "
                                      f"{r} reads {', '.join(sorted(got or [])) or 'no emerge'}"))
    return list(dict.fromkeys(out))


def faces(script):
    """[(name, that face's script)]: a two-faced card's script holds both, parted by a line ALTERNATE."""
    out = []
    for part in re.split(r"(?m)^ALTERNATE\s*$", script):
        m = re.search(r"(?m)^Name:(.+)$", part)
        if m:
            out.append((m[1].strip(), part))
    return out


def check_cards(gorge, scripts, fetch=True):
    """[{card, findings, unchecked}] for {card name: script text or None}. Each face is checked against its own reading."""
    split = {name: faces(s) if s is not None else [] for name, s in scripts.items()}
    data = load(gorge, [face for parts in split.values() for face, _ in parts], fetch)
    out = []
    for name, script in scripts.items():
        findings, unchecked = [], []
        for face, part in split[name]:
            readings = {r: data[r][face] for r in READERS if face in data[r]}
            missing = [r for r in READERS if r not in readings]
            unchecked += missing if len(split[name]) == 1 else [f"{r} for {face}" for r in missing]
            findings += [(r, m if len(split[name]) == 1 else f"{face}: {m}") for r, m in check_script(part, readings)]
        checked = bool(split[name]) and len(unchecked) < len(READERS) * len(split[name])
        out.append({"card": name, "script": script is not None, "checked": checked, "unchecked": unchecked,
                    "findings": [{"rule": r, "message": m} for r, m in findings]})
    return out


def format_results(results):
    lines = []
    for r in results:
        if not r["script"]:
            lines.append(f"{r['card']}: NOT CHECKED, no Forge script found")
            continue
        state = f"{len(r['findings'])} to look at" if r["findings"] else "no disagreement found"
        if not r.get("checked", len(r["unchecked"]) < len(READERS)):
            state = "NOT CHECKED, neither reader has this card"
        elif r["unchecked"]:
            state += f" (no reading from {', '.join(r['unchecked'])})"
        lines.append(f"{r['card']}: {state}")
        lines += [f"  [{f['rule']}] {f['message']}" for f in r["findings"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    import card_spec
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("gorge", type=Path, help="engine checkout with .cards/")
    p.add_argument("cards", nargs="+", help="printed card names")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    scripts = {c: card_spec._find_forge_script(a.gorge, c)[1] for c in a.cards}
    try:
        results = check_cards(a.gorge, scripts)
    except ReadingsError as e:
        print(f"card_readings: could not run: {e}", file=sys.stderr)
        return 2
    print(json.dumps(results, indent=2) if a.json else format_results(results), end="")
    if any(r["findings"] for r in results):
        return 1
    return 0 if all(r["checked"] for r in results) else 2


if __name__ == "__main__":
    sys.exit(main())
