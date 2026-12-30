#!/usr/bin/env python3
"""Outside sources for a card spec packet (tools/card_spec.py packet). Nothing fetched here is committed.

  Scryfall       card text, keywords and official rulings (api.scryfall.com)
  Academy Ruins  what the Comprehensive Rules changed when a set came out (api.academyruins.com; we call the public
                 API and copy none of its code, which is AGPL)
  XMage          its JUnit tests that use the card (github.com/magefree/mage, MIT; read for expected behaviour)

RulesGuru is deliberately absent: its terms bar using its questions for machine-learning work without permission.

A source that cannot be reached raises SourceError. The packet then says so: a failed fetch must never read as
"this card has no rulings".

Downloads are cached under .cache/card-sources in this repository (MTG_CARD_CACHE moves it).
"""
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(os.environ.get("MTG_CARD_CACHE", ROOT / ".cache/card-sources"))
SCRYFALL = "https://api.scryfall.com"
RUINS = "https://api.academyruins.com"
XMAGE_URL = "https://github.com/magefree/mage.git"
XMAGE_TESTS = "Mage.Tests/src/test/java"
# A generic client name: no person or project is named to an outside service.
HEADERS = {"User-Agent": "mtg-card-spec/1.0", "Accept": "application/json"}


class SourceError(Exception):
    pass


def _http(url, body=None):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers={**HEADERS, **({"Content-Type": "application/json"} if body else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise SourceError(f"{urllib.parse.urlsplit(url).netloc}: {e}") from e


def _cached(key, make, keep=bool):
    """keep: whether a value is worth keeping. An absence may be filled in later, so it is asked again."""
    path = CACHE / (re.sub(r"[^A-Za-z0-9]+", "_", key).strip("_") + ".json")
    if path.is_file():
        try:
            return json.loads(path.read_text())
        except ValueError:
            pass    # half written: fetch it again
    value = make()
    if keep(value):
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        part.write_text(json.dumps(value))
        part.replace(path)
    return value


# ---- Scryfall --------------------------------------------------------------

def _card_entry(card, fetch):
    faces = card.get("card_faces") or [card]
    text = "\n//\n".join(f.get("oracle_text", "") for f in faces)
    rulings = fetch(card["rulings_uri"])["data"]
    return {"name": card["name"], "oracle_text": text, "keywords": card.get("keywords", []),
            "rulings": [{"date": r.get("published_at", ""), "text": r["comment"].strip()} for r in rulings]}


def scryfall(names, fetch=_http, pause=0.5):
    """{name asked for: {name, oracle_text, keywords, rulings} or None if Scryfall knows no such card}."""
    out = {}
    for name in names:
        def one(name=name):
            front = name.split(" // ")[0]
            found = fetch(f"{SCRYFALL}/cards/collection", {"identifiers": [{"name": front}]})["data"]
            time.sleep(pause)
            if not found:
                return None
            entry = _card_entry(found[0], fetch)
            time.sleep(pause)
            return entry
        # a card without rulings may get them; delete .cache/card-sources to refresh the rest
        out[name] = _cached(f"scryfall_{name}", one, keep=lambda v: bool(v and v["rulings"]))
    return out


# ---- Academy Ruins ---------------------------------------------------------

def rules_changes(set_code, fetch=_http):
    """The Comprehensive Rules diff that arrived with a set: {sourceSet, destSet, creationDay, changes, moves}."""
    code = set_code.upper()
    return _cached(f"cr_diff_{code}", lambda: fetch(f"{RUINS}/diff/cr?" + urllib.parse.urlencode({"new": code})))


def sort_changes(diff, keywords):
    """(changes that bear on the batch, the numbers of the others). A change bears if it names one of the keywords
    or adds a keyword or keyword action (rules 701 and 702)."""
    words = [k.lower() for k in keywords or []]
    bear, rest = [], []
    for c in diff.get("changes", []):
        rule = c.get("new") or c.get("old") or {}
        number, text = rule.get("ruleNumber", "?"), rule.get("ruleText", "")
        added = c.get("old") is None and re.match(r"70[12]\.", number)
        if keywords is None or added or any(re.search(rf"\b{re.escape(w)}\b", text.lower()) for w in words):
            state = "new" if c.get("old") is None else "removed" if c.get("new") is None else "changed"
            bear.append({"rule": number, "state": state, "text": text})
        else:
            rest.append(number)
    return bear, rest


# ---- XMage -----------------------------------------------------------------

def xmage_checkout(path=None, clone=True):
    """A sparse checkout of XMage's tests: the one given, or one kept in the cache."""
    if path:
        root = Path(path)
    else:
        root = CACHE / "xmage"
        if not (root / XMAGE_TESTS).is_dir():
            if not clone:
                raise SourceError("no XMage checkout cached")
            # made beside its place and moved there whole, so that a broken one is never read as complete
            part = root.with_name("xmage.part")
            for old in (part, root):
                shutil.rmtree(old, ignore_errors=True)
            part.parent.mkdir(parents=True, exist_ok=True)
            for cmd, cwd in ((["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", XMAGE_URL, str(part)], None),
                             (["git", "sparse-checkout", "set", XMAGE_TESTS], part)):
                r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=900)
                if r.returncode:
                    raise SourceError(f"XMage clone failed: {r.stderr.strip()[-300:]}")
            part.rename(root)
    if not (root / XMAGE_TESTS).is_dir():
        raise SourceError(f"{root} has no {XMAGE_TESTS}")
    return root


def java_methods(text):
    """[(name, source)] of the @Test methods, by matching braces outside strings and comments."""
    blank = re.sub(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|//[^\n]*|/\*.*?\*/', lambda m: " " * len(m[0]), text, flags=re.S)
    out = []
    for m in re.finditer(r"@Test\b(?:\s*\([^)]*\))?(?:\s*@\w+(?:\s*\([^)]*\))?)*\s*public\s+void\s+(\w+)\s*\([^)]*\)[^{;]*\{", blank):
        depth, i = 1, m.end()
        while i < len(blank) and depth:
            depth += {"{": 1, "}": -1}.get(blank[i], 0)
            i += 1
        out.append((m[1], text[m.start():i]))
    return out


def xmage_tests(root, names):
    """{card: [{path, methods: [(name, source)]}]}. A card's own test file gives every method; another file only the
    methods that use the card, by its name or by a constant holding it."""
    out = {n: [] for n in names}
    files = sorted((Path(root) / XMAGE_TESTS).rglob("*.java"))
    # XMage names a split card by both halves, other two-faced cards by the front
    wanted = {n: {f'"{n}"', f'"{n.split(" // ")[0]}"'} for n in names}
    for path in files:
        text = path.read_text(errors="replace")
        for name, literals in wanted.items():
            if not any(x in text for x in literals):
                continue
            own = path.stem.lower() == re.sub(r"[^a-z0-9]", "", name.split(" // ")[0].lower()) + "test"
            either = "|".join(map(re.escape, sorted(literals)))
            constants = re.findall(rf"\bString\s+(\w+)\s*=\s*(?:{either})", text)
            uses = re.compile("|".join([either, *(rf"\b{c}\b" for c in constants)]))
            methods = [(m, src) for m, src in java_methods(text) if own or uses.search(src)]
            if methods:
                out[name].append({"path": str(path.relative_to(root)), "own": own, "methods": methods})
    for found in out.values():
        found.sort(key=lambda f: not f["own"])
    return out
