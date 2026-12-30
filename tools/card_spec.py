#!/usr/bin/env python3
"""Prepare card spec packets and audit card-implementation diffs for hygiene.

Subcommands:
    packet --gorge PATH [--set CODE] [--offline] [--rulings JSON] [--xmage DIR] [--json] CARD [CARD ...]
        What to read before coding a batch: card text and official rulings (Scryfall, or --rulings), the rules
        changes of the set (Academy Ruins, with --set), XMage's tests of each card, what the two pinned parsers
        say against the Forge script (tools/card_readings.py), canonicalisation notes and our own claims and
        scenarios. --offline uses only what is on disk. See tools/card_sources.py.

    audit PATH_TO_GORGE [--base REF] [--strict] [--json]
        Inspects `git diff <base>..HEAD` in a gorge checkout for known card
        implementation anti-patterns:
          - spell-description-match: kgen matching English SpellDescription text
          - english-text-match: the same on other English parameters, or in engine/
          - one-card-code: a new dirac/kgen lowering file that names exactly one card
          - borrowed-bit: a flag or value packed into bits of a field kept for something else
          - unregistered-approximation: a stand-in in a changed line's file with no entry in
            tools/known_approximations.tsv
          - card-name-rewrite: literal entries added to engine/cards/canon_misstated.go
          - manifest-accretion: new ExtOp / TrigFlags6 / rsvN reserve carving
          - exact-param-count: exact `len(x.Params) == N` / `!= N` (N >= 2) in dirac/kgen/

    approximations PATH_TO_GORGE
        Every comment in dirac/ and engine/ that declares a stand-in in one of the usual phrases (STAND_IN; one put
        another way is missed), set against tools/known_approximations.tsv:
        lists the ones with no entry and the entries whose comment is gone. Exit 1 if either exists.
        (gorge's own docs/agents/known-approximations/ is a closing register that takes no new lines, so the entries
        live here.)
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


REGISTER = ROOT / "tools/known_approximations.tsv"
ENGINE_DIRS = ("dirac", "engine")
# Words that declare a stand-in. "Over-approximation" is left out: in gorge it names a sound, deliberately wide check.
STAND_IN = re.compile(
    r"known approximation|an approximation of|approximation here|accepted approximation|the same approximation|"
    r"disclosed approximation|deterministic approximation|greedy approximation|as an approximation|"
    r"flag-only approximation|approximation\)|is an approximation|an approximation that|approximated here|we approximate|approximates it|"
    r"(?:kernel|we) plays? no card|plays no card that|"
    r"no card in the (?:card )?pool|no pool card|no supported card", re.I)
NOT_STAND_IN = re.compile(r"over-approximat|never approximated|not approximated|not an approximation|rather than an approximation|"
                          r"previously a known approximation", re.I)
# English parameters of a Forge script. SpellDescription in kgen keeps its own, stricter rule.
ENGLISH = r'"(?:SpellDescription|TriggerDescription|StackDescription|Description|Oracle)"'
ENGLISH_READ = re.compile(r'(?:\bstr\(|\[)' + ENGLISH + r'[)\]]|\bPK(?:Spell|Trigger|Stack)?Description\b|\bPKOracle\b')
COMPARES = re.compile(r'Contains\(|HasPrefix\(|HasSuffix\(|EqualFold\(|MatchString\(|[=!]=\s*"[^"]')
BORROWED = (
    # a named bit or-ed into (or cleared from) a field whose name doesn't say it holds flags
    re.compile(r"\.(?!\w*(?:[Ff]lag|[Mm]ask|[Bb]it|[Ss]et|[Ss]een|[Uu]sed|[Kk]inds?)\w*\s*(?:\||&\^)=)\w+\s*(?:\|=|&\^=)\s*\w*[Bb]it\b"),
    # a lone bit constant of a type that isn't a flag type
    re.compile(r"^\s*(?:const\s+)?\w+\s+(?!\w*(?:[Ff]lag|[Mm]ask|[Bb]it|[Ss]et))[A-Za-z]\w*\s*=\s*1\s*<<\s*\d+"),
    # a value packed above another in one word
    re.compile(r"\|\s*[\w.]+\([^()]*(?:\([^()]*\))?[^()]*\)\s*<<\s*\d+|&\s*0x[0-9A-Fa-f]+\)\s*<<\s*\d+"),
)


def card_names(gorge_path, one_word=False):
    """The printed names of every card script, both faces. Without one_word only the multi-word ones: a one-word name
    reads like any other word."""
    cf = Path(gorge_path) / ".cards/cardsfolder"
    names = set()
    if cf.is_dir():
        for p in cf.rglob("*.txt"):
            for name in re.findall(r"(?m)^Name:(.+)$", p.read_text(errors="replace")):
                if one_word or " " in name.strip():
                    names.add(name.strip())
    return names


def _comment_key(line):
    return " ".join(line.strip().lstrip("/").split())


def stand_ins(gorge_path, files=None):
    """[(file, line number, comment text)] for every comment that declares a stand-in."""
    out = []
    gorge_path = Path(gorge_path)
    paths = [gorge_path / f for f in files] if files is not None else [p for d in ENGINE_DIRS for p in sorted((gorge_path / d).rglob("*.go"))]
    for p in paths:
        if p.suffix != ".go" or p.name.endswith("_test.go") or not p.is_file():
            continue
        rel = str(p.relative_to(gorge_path))
        if not rel.startswith(tuple(d + "/" for d in ENGINE_DIRS)):
            continue
        for block in comment_blocks(p.read_text(errors="replace")):
            joined = " ".join(c for _, c in block)
            for m in STAND_IN.finditer(joined):
                sentence = joined[max(m.start() - 60, 0):m.end() + 20]
                if NOT_STAND_IN.search(sentence):
                    continue
                # the entry is keyed by the line the words start on
                at = 0
                for n, text in block:
                    at += len(text) + 1
                    if m.start() < at:
                        if (rel, n, text) not in out:
                            out.append((rel, n, text))
                        break
    return out


def comment_blocks(text):
    """[[(line number, comment text)]] for each run of commented lines: a phrase may be split over two."""
    blocks, last = [], -2
    for n, line in enumerate(text.splitlines(), 1):
        if "//" not in line:
            continue
        if n != last + 1:
            blocks.append([])
        blocks[-1].append((n, _comment_key(line[line.index("//"):])))
        last = n
    return blocks


def load_register(path=REGISTER):
    """{(file, comment text): what the stand-in assumes}. Tab-separated: file, comment, note."""
    out = {}
    if Path(path).is_file():
        for n, line in enumerate(Path(path).read_text().splitlines(), 1):
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) != 3 or not all(x.strip() for x in parts):
                raise ValueError(f"{path}:{n}: expected file, comment and note separated by tabs")
            out[(parts[0], parts[1])] = parts[2]
    return out


def unregistered(found, register):
    return [{"severity": "warn", "rule": "unregistered-approximation", "file": f, "line": n,
             "message": f"stand-in with no entry in tools/known_approximations.tsv: {text[:140]}"}
            for f, n, text in found if (f, text) not in register]


def _norm_name(name):
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def _slug_name(name):
    s = name.lower().replace("'", "")
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s


def _find_forge_script(gorge_path, card_name):
    """Return (relative_path_or_None, text_or_None) for card_name in .cards/cardsfolder."""
    cf = Path(gorge_path) / ".cards" / "cardsfolder"
    if not cf.is_dir():
        return None, None
    slug = _slug_name(card_name)
    first = slug[0] if slug else "_"
    direct = cf / first / f"{slug}.txt"
    if direct.is_file():
        return str(direct.relative_to(gorge_path)), direct.read_text(errors="replace")
    # Fallback scan in first-letter directory by Name: line.
    folder = cf / first
    want = _norm_name(card_name)
    if folder.is_dir():
        for p in sorted(folder.glob("*.txt")):
            text = p.read_text(errors="replace")
            m = re.search(r"(?m)^Name:\s*(.+?)\s*$", text)
            if m and _norm_name(m.group(1)) == want:
                return str(p.relative_to(gorge_path)), text
    return None, None


def _canon_hits(gorge_path, card_name, script_text):
    """Check whether canon_misstated.go or canon_upstream.go touches this card."""
    hits = []
    mis = Path(gorge_path) / "engine/cards/canon_misstated.go"
    if mis.is_file():
        text = mis.read_text(errors="replace")
        if card_name in text:
            hits.append("engine/cards/canon_misstated.go mentions card name")
    up = Path(gorge_path) / "engine/cards/canon_upstream.go"
    if up.is_file() and script_text:
        text = up.read_text(errors="replace")
        m = re.search(r"var upstreamMarkers = \[.*?\]\[\]byte\{(.*?)\}", text, re.S)
        if m:
            markers = re.findall(r'\[\]byte\("([^"]+)"\)', m.group(1))
            for name in re.findall(r"(?m)^\s*(\w+),", m.group(1)):  # a marker kept in a variable of its own
                markers += re.findall(rf'(?m)^var {name} = \[\]byte\("([^"]+)"\)', text)
            matched = [mk for mk in markers if mk in script_text]
            if matched:
                hits.append(f"engine/cards/canon_upstream.go markers present: {', '.join(matched)}")
    return hits


def load_rulings(rulings_path):
    """Rulings by card name, from MTGJSON's AtomicCards.json or a plain {"Card Name": ["ruling", ...]} file.

    Returns {normalized_card_name: [{"date": str, "text": str}]}. A two-faced card ("Front // Back") is found by either face.
    Any other shape is an error: a file that can't be read must not look like a card without rulings.
    """
    if not rulings_path:
        return {}
    raw = json.loads(Path(rulings_path).read_text())
    if not isinstance(raw, dict):
        raise ValueError(f"{rulings_path}: expected MTGJSON AtomicCards or {{name: [rulings]}}; Scryfall's bulk rulings name no cards")
    out = {}
    if isinstance(raw.get("data"), dict):
        rows = {name: [r for face in faces for r in face.get("rulings") or []] for name, faces in raw["data"].items()}
    else:
        rows = raw
    for name, rulings in rows.items():
        found = []
        for r in rulings:
            r = {"date": "", "text": r.strip()} if isinstance(r, str) else {"date": r.get("date", ""), "text": r["text"].strip()}
            if r not in found:
                found.append(r)
        for n in {name, *name.split(" // ")}:
            out.setdefault(_norm_name(n), []).extend(found)
    return out


def _collect_scenarios(gorge_path, card_name, top_root=ROOT):
    """Collect claims and scenario file references matching card_name."""
    want = _norm_name(card_name)
    claims_found = []
    claims_path = Path(top_root) / "tools/preme/claims.json"
    if claims_path.is_file():
        data = json.loads(claims_path.read_text())
        for c in data.get("claims", []):
            if _norm_name(c.get("card", "")) == want:
                claims_found.append({
                    "id": c.get("id", ""),
                    "mechanic": c.get("mechanic", ""),
                    "claim": c.get("claim", ""),
                    "cr": c.get("rules", {}).get("cr", []),
                    "open_issues": [a["id"] for a in c.get("assertions", []) if a.get("issue")],
                })

    scenario_refs = []
    search_dirs = [
        ("preme-faults", Path(top_root) / "tools/preme/faults"),
        ("preme-cases", Path(top_root) / "tools/preme/cases"),
        ("argentum", Path(top_root) / "tools/argentum/scenarios"),
        ("scenbridge", Path(gorge_path) / "dirac/oracle/testdata/scenbridge/scenarios"),
    ]
    for label, d in search_dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.json")):
            try:
                doc = json.loads(p.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            doc_card = doc.get("card", "") if isinstance(doc, dict) else ""
            if _norm_name(doc_card) == want:
                n = len(doc.get("scenarios", []))
                rel = str(p.relative_to(top_root)) if p.is_relative_to(top_root) else str(p.relative_to(gorge_path))
                scenario_refs.append({"source": label, "path": rel, "count": n})
    return claims_found, scenario_refs


def fetch_outside(gorge_path, cards, scripts, set_code=None, xmage=None):
    """What the outside sources say. Each is fetched on its own; one that fails is recorded, never silently empty."""
    import card_readings
    import card_sources
    out = {"failed": []}

    def attempt(label, make):
        try:
            return make()
        except (card_sources.SourceError, card_readings.ReadingsError, OSError, subprocess.SubprocessError, ValueError, KeyError) as e:
            out["failed"].append(f"{label}: {e}")
            return None

    out["scryfall"] = attempt("card text and rulings", lambda: card_sources.scryfall(cards))
    out["cr"] = attempt(f"rules changes of {set_code}", lambda: card_sources.rules_changes(set_code)) if set_code else None
    out["xmage"] = attempt("XMage tests", lambda: card_sources.xmage_tests(card_sources.xmage_checkout(xmage), cards))
    out["readings"] = attempt("parser check", lambda: {r["card"]: r for r in card_readings.check_cards(gorge_path, scripts)})
    return out


def build_packet(gorge_path, cards, rulings_path=None, top_root=ROOT, outside=None):
    """outside: fetch_outside's result, or None to use only what is on disk."""
    outside = outside or {}
    rulings_map = load_rulings(rulings_path)
    items = []
    for card in cards:
        script_path, script_text = _find_forge_script(gorge_path, card)
        oracle_line = ""
        if script_text:
            m = re.search(r"(?m)^Oracle:\s*(.+?)\s*$", script_text)
            if m:
                oracle_line = m.group(1)
        claims, scenarios = _collect_scenarios(gorge_path, card, top_root=top_root)
        known = outside.get("scryfall")
        found = known.get(card) if known else None
        if found:
            oracle_line = found["oracle_text"] or oracle_line
        reading = (outside.get("readings") or {}).get(card)
        tests = (outside.get("xmage") or {}).get(card)
        items.append({
            "card": card,
            "forge_script": script_path,
            "oracle_line_present": bool(oracle_line),
            "oracle_text": oracle_line,
            "canon_notes": _canon_hits(gorge_path, card, script_text),
            "rulings": rulings_map.get(_norm_name(card)) or (found["rulings"] if found else []),
            "rulings_checked": bool(rulings_path or found),
            "unknown_to_scryfall": known is not None and found is None,
            "keywords": found["keywords"] if found else [],
            "readings": reading,
            "xmage": tests,
            "claims": claims,
            "scenarios": scenarios,
        })
    return items


XMAGE_LINES = 80    # test source shown per card; the file paths cover the rest


def _format_cr(cr, keywords):
    import card_sources
    # without the cards' keywords nothing can be left out
    bear, rest = card_sources.sort_changes(cr, keywords) if keywords is not None else card_sources.sort_changes(cr, None)
    lines = [f"## Rules changes: {cr.get('sourceSet')} to {cr.get('destSet')} ({cr.get('creationDay')})", ""]
    lines += [f"- **{c['rule']}** ({c['state']}): {c['text']}" for c in bear] or ["- none names a keyword of this batch or adds one"]
    if rest:
        lines.append(f"- Also changed, not naming the batch's keywords: {', '.join(rest)}")
    return lines + [""]


def _format_xmage(files):
    lines = [f"- **XMage tests ({sum(len(f['methods']) for f in files)} in {len(files)} files, MIT):**"]
    lines += [f"  - `{f['path']}`: {', '.join(m for m, _ in f['methods'])}" for f in files]
    left = XMAGE_LINES
    for f in files:
        for _, src in f["methods"]:
            body = src.splitlines()
            if len(body) <= left:
                lines += ["", "```java", *body, "```"]
                left -= len(body)
    return lines


def format_packet_md(items, outside=None):
    outside = outside or {}
    lines = ["# Card Spec Packet", ""]
    lines.append("_Note: local Forge script path is shown for review only; never commit Forge scripts or generated tables._")
    lines.append("Write the expected result from the card text and rulings first; agreeing with gorge is not proof.")
    lines.append("RulesGuru's questions are not fetched: its terms bar machine-learning use without permission.")
    lines.append("")
    for failed in outside.get("failed", []):
        lines.append(f"**NOT FETCHED**, so nothing below speaks for it: {failed}")
        lines.append("")
    if outside.get("cr"):
        keywords = sorted({k for it in items for k in it["keywords"]}) if outside.get("scryfall") else None
        if keywords is None:
            lines += ["The cards' keywords are unknown, so every rules change is listed.", ""]
        lines += _format_cr(outside["cr"], keywords)
    for it in items:
        lines.append(f"## {it['card']}")
        lines.append(f"- **Forge script:** `{it['forge_script'] or 'NOT FOUND'}`")
        if it["oracle_text"]:
            lines.append(f"- **Oracle:** {it['oracle_text']}")
        if it["canon_notes"]:
            for note in it["canon_notes"]:
                lines.append(f"- **Canonicalisation:** {note}")
        if it["rulings"]:
            lines.append(f"- **Official rulings ({len(it['rulings'])}):**")
            for r in it["rulings"]:
                date = f"{r['date']}: " if r["date"] else ""
                lines.append(f"  - {date}{r['text']}")
        elif it.get("rulings_checked"):
            lines.append("- **Official rulings:** none published")
        else:
            lines.append("- **Official rulings:** none loaded (pass `--rulings JSON`, MTGJSON AtomicCards or name: [rulings])")
        if it.get("unknown_to_scryfall"):
            lines.append("- **Scryfall knows no card of this name:** check the spelling")
        reading = it.get("readings")
        if reading:
            import card_readings
            lines.append("- **Parsers against the script:** " + card_readings.format_results([reading]).strip().replace("\n", "\n  -"))
        if it.get("xmage"):
            lines += _format_xmage(it["xmage"])
        elif it.get("xmage") is not None:
            lines.append("- **XMage tests:** none use this card")
        if it["claims"]:
            lines.append(f"- **Reviewed claims ({len(it['claims'])}):**")
            for c in it["claims"]:
                cr = f" (CR {', '.join(c['cr'])})" if c["cr"] else ""
                open_i = f" [open: {', '.join(c['open_issues'])}]" if c["open_issues"] else ""
                lines.append(f"  - `{c['id']}`{cr}: {c['claim']}{open_i}")
        else:
            lines.append("- **Reviewed claims:** none yet (add to `tools/preme/claims.json`)")
        if it["scenarios"]:
            lines.append(f"- **Existing scenarios ({len(it['scenarios'])} files):**")
            for s in it["scenarios"]:
                lines.append(f"  - [{s['source']}] `{s['path']}` ({s['count']} scenarios)")
        else:
            lines.append("- **Existing scenarios:** none found")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _git(gorge_path, *args):
    r = subprocess.run(["git", *args], cwd=gorge_path, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {gorge_path}: {r.stderr.strip()}")
    return r.stdout


def audit_diff_text(diff_text, name_status_text, strict=False, names=()):
    """Analyse unified diff + `--name-status` output and return list of findings.

    Each finding is dict(severity, rule, file, line, message).
    Severity is "error" (fails with --strict) or "warn" (advisory).
    """
    findings = []
    added_files = []
    for row in name_status_text.splitlines():
        parts = row.split("\t")
        if len(parts) < 2:
            continue
        status, path = parts[0], parts[-1]
        if status.startswith("A"):
            added_files.append(path)

    for path in added_files:
        if path.startswith("dirac/manifest/ExtOp/"):
            findings.append({
                "severity": "warn",
                "rule": "manifest-accretion",
                "file": path,
                "line": 0,
                "message": "New ExtOp added; check if SetExpr, PredProg, or an existing parameterized op covers this.",
            })
        elif path.startswith("dirac/manifest/TrigFlags6/"):
            findings.append({
                "severity": "warn",
                "rule": "manifest-accretion",
                "file": path,
                "line": 0,
                "message": "New TrigFlags6 bit added; prefer a parameterized trigger limit/field over flag accretion.",
            })

    cur_file = None
    cur_line = 0
    new_lowerers = {p: {} for p in added_files if re.match(r"dirac/kgen/lower_\w+\.go$", p) and not p.endswith("_test.go")}
    name_re = None
    if new_lowerers and names:
        name_re = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")\b")
    # A line that only moved, or was indented again, is not new.
    removed = {ln[1:].strip() for ln in diff_text.splitlines() if ln.startswith("-") and not ln.startswith("---")}
    for raw in diff_text.splitlines():
        if raw.startswith("+++ b/"):
            cur_file = raw[6:].strip()
            continue
        if raw.startswith("@@ "):
            m = re.search(r"\+(\d+)", raw)
            cur_line = int(m.group(1)) if m else 0
            continue
        if raw.startswith("+++") or raw.startswith("---"):
            continue
        if raw.startswith("+"):
            body = raw[1:]
            line_no = cur_line
            cur_line += 1
            if not cur_file:
                continue
            if name_re and cur_file in new_lowerers:
                for m in name_re.finditer(body):
                    new_lowerers[cur_file].setdefault(m[0], line_no)
            is_test = cur_file.endswith("_test.go")
            if cur_file.startswith("dirac/kgen/") and not is_test:
                # Reading the text's value, not naming its key (`k == "SpellDescription"` only skips it).
                if not body.lstrip().startswith("//") and body.strip() not in removed and re.search(r'(?:\bstr\(|\[)"SpellDescription"[)\]]', body) and re.search(r'Contains\(|HasPrefix\(|HasSuffix\(|EqualFold\(|[=!]=\s*"[^"]', body):
                    findings.append({
                        "severity": "error" if strict else "warn",
                        "rule": "spell-description-match",
                        "file": cur_file,
                        "line": line_no,
                        "message": "kgen matches English SpellDescription text; brittle against upstream wording changes.",
                    })
                if re.search(r"\blen\(\w+\.Params\)\s*(?:==|!=)\s*(?:[2-9]|\d{2,})\b", body):
                    findings.append({
                        "severity": "warn",
                        "rule": "exact-param-count",
                        "file": cur_file,
                        "line": line_no,
                        "message": "Exact param-count check in kgen; prefer newParams + consume + unread() so harmless params do not break matching.",
                    })
            if cur_file == "engine/cards/canon_misstated.go" and re.match(r'\s*"[^"]+"\s*:\s*rewrites\(', body):
                findings.append({
                    "severity": "warn",
                    "rule": "card-name-rewrite",
                    "file": cur_file,
                    "line": line_no,
                    "message": "By-card-name script rewrite added; ensure Scryfall/CR ruling citation and upstream issue.",
                })
            if cur_file == "dirac/gen.go" and re.search(r"\brsvN\s*=", body):
                findings.append({
                    "severity": "warn",
                    "rule": "manifest-accretion",
                    "file": cur_file,
                    "line": line_no,
                    "message": "rsvN reserve arithmetic modified; check whether state belongs in a cold/unified store instead.",
                })
            if not is_test and cur_file.endswith(".go") and cur_file.startswith(("dirac/", "engine/")):
                code = body.split("//")[0]
                if body.strip() not in removed:
                    # kgen's SpellDescription reads are the rule above
                    wanted = not (cur_file.startswith("dirac/kgen/") and '"SpellDescription"' in code)
                    if wanted and ENGLISH_READ.search(code) and COMPARES.search(code):
                        findings.append({
                            "severity": "warn",
                            "rule": "english-text-match",
                            "file": cur_file,
                            "line": line_no,
                            "message": "matches English card text; read the structured parameter, or say why none will do.",
                        })
                    if "hmix" not in code and any(r.search(code) for r in BORROWED):
                        findings.append({
                            "severity": "warn",
                            "rule": "borrowed-bit",
                            "file": cur_file,
                            "line": line_no,
                            "message": f"bits packed into another field; prefer a field or a general limit: {code.strip()[:100]}",
                        })
        elif not raw.startswith("-"):
            cur_line += 1

    for path, found in new_lowerers.items():
        if len(found) == 1:
            (card, line_no), = found.items()
            findings.append({
                "severity": "warn",
                "rule": "one-card-code",
                "file": path,
                "line": line_no,
                "message": f"new lowering file that names one card only ({card}); compose it from the set and predicate "
                           "programs if they can say it.",
            })

    return findings


def audit_repo(gorge_path, base="HEAD~1", head="HEAD", strict=False):
    rev = base if head in (None, "WORKTREE") else f"{base}..{head}"
    name_status = _git(gorge_path, "diff", "--relative", "--name-status", rev)
    diff_text = _git(gorge_path, "diff", "--relative", "-U0", rev)
    if head in (None, "WORKTREE"):
        # git diff leaves out files it has never been told about
        for path in _git(gorge_path, "ls-files", "--others", "--exclude-standard").splitlines():
            text = Path(gorge_path, path).read_text(errors="replace") if path.endswith(".go") or path.startswith("dirac/manifest/") else ""
            name_status += f"\nA\t{path}"
            diff_text += f"\n+++ b/{path}\n@@ -0,0 +1 @@\n" + "".join(f"+{line}\n" for line in text.splitlines())
    changed = [row.split("\t")[-1] for row in name_status.splitlines() if "\t" in row]
    names = card_names(gorge_path) if any(p.startswith("dirac/kgen/lower_") for p in changed) else ()
    findings = audit_diff_text(diff_text, name_status, strict=strict, names=names)
    return findings + unregistered(stand_ins(gorge_path, changed), load_register())


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("packet", help="Build a spec packet for one or more cards.")
    sp.add_argument("--gorge", type=Path, required=True, help="Gorge checkout with .cards/")
    sp.add_argument("--rulings", type=Path, help="MTGJSON AtomicCards.json, or a {name: [rulings]} file")
    sp.add_argument("--top", type=Path, default=ROOT, help="Top repo root (for claims/preme/argentum)")
    sp.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    sp.add_argument("--set", dest="set_code", help="set code, for the rules changes that came with it (MH3, BLB)")
    sp.add_argument("--xmage", type=Path, help="an XMage checkout to read, instead of fetching one")
    sp.add_argument("--offline", action="store_true", help="only what is on disk: no downloads")
    sp.add_argument("cards", nargs="+", help="Printed card names")

    sa = sub.add_parser("audit", help="Audit a gorge diff for card-implementation hygiene issues.")
    sa.add_argument("gorge", type=Path, help="Gorge checkout")
    sa.add_argument("--base", default="HEAD~1", help="Base git ref (default: HEAD~1)")
    sa.add_argument("--head", default="HEAD", help="Head git ref, or WORKTREE for uncommitted changes too (default: HEAD)")
    sa.add_argument("--strict", action="store_true", help="Exit 1 on spell-description-match")
    sa.add_argument("--json", action="store_true", help="Output JSON")

    sx = sub.add_parser("approximations", help="Set every declared stand-in against the register.")
    sx.add_argument("gorge", type=Path, help="Gorge checkout")

    a = p.parse_args(argv)
    if a.cmd == "approximations":
        register = load_register()
        found = stand_ins(a.gorge)
        missing = unregistered(found, register)
        stale = sorted(set(register) - {(f, t) for f, _, t in found})
        for f in missing:
            print(f"NO ENTRY  {f['file']}:{f['line']}: {f['message']}")
        for file, text in stale:
            print(f"STALE ENTRY  {file}: {text}")
        print(f"card_spec approximations: {len(found)} stand-ins, {len(missing)} without an entry, {len(stale)} stale entries")
        return 1 if missing or stale else 0
    if a.cmd == "packet":
        outside = None
        if not a.offline:
            scripts = {c: _find_forge_script(a.gorge, c)[1] for c in a.cards}
            outside = fetch_outside(a.gorge, a.cards, scripts, set_code=a.set_code, xmage=a.xmage)
        items = build_packet(a.gorge, a.cards, rulings_path=a.rulings, top_root=a.top, outside=outside)
        if a.json:
            print(json.dumps({"cards": items, "rules_changes": (outside or {}).get("cr"), "not_fetched": (outside or {}).get("failed", [])}, indent=2))
        else:
            print(format_packet_md(items, outside), end="")
        return 0

    findings = audit_repo(a.gorge, base=a.base, head=a.head, strict=a.strict)
    if a.json:
        print(json.dumps(findings, indent=2))
    else:
        if not findings:
            print(f"card_spec audit ({a.base}..{a.head}): clean (0 findings)")
        else:
            counts = {}
            for f in findings:
                counts[f["rule"]] = counts.get(f["rule"], 0) + 1
            summary = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
            print(f"card_spec audit ({a.base}..{a.head}): {len(findings)} findings ({summary})")
            for f in findings:
                loc = f"{f['file']}:{f['line']}" if f["line"] else f["file"]
                print(f"  [{f['severity']}] {f['rule']} {loc}: {f['message']}")
    has_err = any(f["severity"] == "error" for f in findings)
    return 1 if has_err else 0


if __name__ == "__main__":
    sys.exit(main())
