#!/usr/bin/env python3
"""Check reviewed claims about what cards must do, against an engine checkout and the base it came from.

    python3 tools/card_behaviour.py PATH_TO_GORGE [--base PATH_TO_BASE_TREE] [--out DIR] [--claim ID]

The claims are in tools/preme/claims.json, one a rule; its header says what each field means. Both trees need their card data
(tools/engine_cards.py). tools/engine_check.py runs this too, and builds the base by itself.

Every assertion is played by itself: the scenario up to that step, asking only that. Four things are reported apart:
  - what each engine does: passed, contradicted (it did something else), unsupported (the engine or the scenario format can't
    play it), incomplete (the check was never reached, or an answer it needs was never asked for), runner error
  - how it was seen: in the engine itself, or for dirac only because it played the same game as gorge ("through gorge")
  - whether gorge and dirac agree over the whole scenario; two engines agreeing never makes a claim true
  - whether the scenario's choices are on dirac's autopay menu, the one the bots are given

An assertion that does not pass is a failure, unless its claim names the open issue AND the base fails in the same way.
Scenarios that were changed since they were reviewed fail too. The imported scenarios (tools/preme/faults and
tools/argentum/scenarios) are played as well and only compared with the base.

Exit 0: no failures. 1: failures. 2: the check itself could not run.
"""
import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from engine_check import run, run_go_tests, test_blocks  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CLAIMS = ROOT / "tools/preme/claims.json"
IMPORTED = {"preme": ROOT / "tools/preme/faults", "argentum": ROOT / "tools/argentum/scenarios"}
ENGINES = ("gorge", "dirac")
CLAIM_FIELDS = ("id", "card", "mechanic", "claim", "rules", "source", "setup", "settings", "assertions")
# the runner's words for an answer or target the scenario gives and the engine never asked for
SOFT = ("unconsumed answer", "unused target")


class RunnerError(Exception):
    """The runner broke, so nothing can be compared."""


# ---- the claims ------------------------------------------------------------

def digest(scenario):
    """Stands for a scenario as it was reviewed: any change to its set-up, moves or expectations changes it."""
    part = {k: v for k, v in scenario.items() if k not in ("why", "cr", "known_bug")}
    return hashlib.sha256(json.dumps(part, sort_keys=True).encode()).hexdigest()[:12]


def load_scenario(ref, tree):
    """("engine:" path in the engine checkout, else path in this repo) + "#" + name: (card, scenario or None)."""
    path, name = ref.split("#", 1)
    path = tree / path.removeprefix("engine:") if path.startswith("engine:") else ROOT / path
    if not path.is_file():
        return "", None
    d = json.loads(path.read_text())
    found = [s for s in d["scenarios"] if s["name"] == name]
    return d.get("card", ""), found[0] if len(found) == 1 else None


def load_claims(path=CLAIMS):
    claims, seen = json.loads(Path(path).read_text())["claims"], set()
    if not claims:
        raise RunnerError(f"{path} holds no claims")
    for c in claims:
        lacks = [f for f in CLAIM_FIELDS if not c.get(f)]
        if lacks:
            raise RunnerError(f"claim {c.get('id')}: no {', '.join(lacks)}")
        if {a.get("role") for a in c["assertions"]} != {"positive", "negative"} and not c.get("no_control"):
            raise RunnerError(f"claim {c['id']}: needs positive and negative assertions, or no_control saying why not")
        for a in c["assertions"]:
            a["key"] = f"{c['id']}/{a['id']}"
            if a["key"] in seen:
                raise RunnerError(f"assertion {a['key']} appears twice")
            seen.add(a["key"])
            if ("scenario" in a) == ("test" in a):
                raise RunnerError(f"{a['key']}: give a scenario or a Go test")
            lacks = [f for f in (("digest", "step", "expect") if "scenario" in a else ("package", "file", "holds", "engines")) if f not in a]
            if lacks:
                raise RunnerError(f"{a['key']}: no {', '.join(lacks)}")
    return claims


def assertions(claims):
    return [a for c in claims for a in c["assertions"]]


def dropped(claims, ref="origin/top/main"):
    """What this repo's ref still checks and this tree doesn't: for the reader, since a claim can be retired on purpose."""
    def git(*args):
        r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else ""

    was = json.loads(git("show", f"{ref}:tools/preme/claims.json") or '{"claims": []}')["claims"]
    gone = sorted({f"{c['id']}/{a['id']}" for c in was for a in c["assertions"]} - {a["key"] for a in assertions(claims)})
    gone += git("diff", "--name-only", "--no-renames", "--diff-filter=D", ref, "--", *map(str, IMPORTED.values())).split()
    return [f"{x} is on {ref} and is no longer checked here" for x in gone]


def weakened(claims, tree):
    """{assertion: why its test no longer checks what was reviewed}."""
    out = {}
    for a in assertions(claims):
        if "test" in a:
            # whether the test exists and runs is seen when it is run
            path = tree / a["file"]
            text = "\n".join(l for l in path.read_text().splitlines() if not l.strip().startswith("//")) if path.is_file() else ""
            gone = [h for h in a["holds"] if h not in text]
            if gone:
                out[a["key"]] = f"{a['file']} no longer has: {gone[0]}"
            continue
        _, s = load_scenario(a["scenario"], tree)
        if s is None:
            out[a["key"]] = f"the scenario is gone: {a['scenario']}"
            continue
        held = s.get("expect", []) if a["step"] == "end" else s["steps"][a["step"]].get("expect", []) if a["step"] < len(s["steps"]) else []
        if a["expect"] not in held:
            out[a["key"]] = f"the scenario no longer expects {json.dumps(a['expect'])} at step {a['step']}"
        elif digest(s) != a["digest"]:
            out[a["key"]] = f"the scenario changed since it was reviewed: read it again, then set digest to {digest(s)}"
    return out


# ---- running ---------------------------------------------------------------

def write_cases(claims, tree, root):
    """One file a claim: each scenario whole ("whole:NAME"), and one cut-down copy an assertion."""
    root.mkdir(parents=True)
    for c in claims:
        files = {}
        for a in c["assertions"]:
            if "scenario" not in a:
                continue
            card, s = load_scenario(a["scenario"], tree)
            if s is None or a["step"] != "end" and a["step"] >= len(s["steps"]):
                continue    # reported by weakened()
            cases = files.setdefault(card, {})
            whole = "whole:" + a["scenario"]
            cases[whole] = {**s, "name": whole}
            last = len(s["steps"]) - 1 if a["step"] == "end" else a["step"]
            if last < 0:
                cases[a["id"]] = {**{k: v for k, v in s.items() if k != "expect"}, "name": a["id"], "steps": [], "expect": [a["expect"]]}
            else:
                steps = [{k: v for k, v in st.items() if k != "expect"} for st in s["steps"][:last + 1]]
                steps[last]["expect"] = [a["expect"]]
                cases[a["id"]] = {**{k: v for k, v in s.items() if k != "expect"}, "name": a["id"], "steps": steps}
        for i, (card, cases) in enumerate(files.items()):
            (root / f"{c['id']}.{i}.json").write_text(json.dumps({"card": card, "scenarios": list(cases.values())}, indent=1))


def bridge(tree, binary, root, out, autopay=False):
    """{case: result} of every scenario under root. The full results stay beside out."""
    want = [f"oracle/{p.relative_to(root)}#{s['name']}" for p in sorted(root.rglob("*.json")) for s in json.loads(p.read_text())["scenarios"]]
    if not want:
        return {}
    rows = Path(f"{out}.jsonl")
    cmd = [str(binary), "-oracle", str(root), "-out", f"{out}.tsv", "-json", str(rows)] + (["-autopay"] if autopay else [])
    rc, text = run(cmd, tree, f"{out}.log", timeout=1800)
    with open(f"{out}.log", "a") as f:
        f.write(f"exit code {rc}\n")
    if rc not in (0, 1) or not rows.exists():
        raise RunnerError(f"scenbridge gave no results (exit {rc}), see {out}.log: {text.strip()[-300:]}")
    got = [json.loads(line) for line in rows.read_text().splitlines()]
    if sorted(r["case"] for r in got) != sorted(want) or len(set(want)) != len(want):
        raise RunnerError(f"scenbridge's cases are not the ones given (missing or twice), see {rows}")
    return {r["case"].removeprefix("oracle/"): r for r in got}


def build(tree, out):
    if (tree / "engine/rules/oracle_autopay.go").exists():
        raise RunnerError(f"{tree} has tools/preme/runner.patch applied, so it is not the engine that would be merged")
    binary = out / "scenbridge"
    rc, text = run(["go", "build", "-o", str(binary), "./dirac/oracle/cmd/scenbridge"], tree, out / "build.log")
    if rc:
        raise RunnerError(f"scenbridge did not build in {tree}: {text.strip()[-300:]}")
    return binary


# ---- reading one result ----------------------------------------------------

def gorge_run(fails):
    """(status, why) of one gorge run that asked for one thing, at its last step."""
    if not fails:
        return "passed", ""
    if any("panic: " in f for f in fails):
        return "runner error", "; ".join(fails)
    hard = [f for f in fails if not any(s in f for s in SOFT)]
    # only a check says "after step N"; anything else stopped the game before it
    if hard and not all(f.startswith("after step ") for f in hard) or len(hard) < len(fails):
        return "incomplete", [f for f in fails if f not in hard or not f.startswith("after step ")][0]
    return "contradicted", hard[0]


def read(r):
    """{engine: {status, via, why}} from one bridge result."""
    detail = r.get("detail", "")
    status, why = gorge_run(r.get("gorge_orig_fails") or [])
    via = "original run only"
    if r.get("gorge_ran"):
        via = "both runs"
        other, other_why = gorge_run(r.get("gorge_fails") or [])
        if other != status:
            status, why = "incomplete", f"gorge's two runs differ: {status}, but from the start dirac uses {other} ({why or other_why})"
    gorge = {"status": status, "via": via, "why": why}
    v = r["verdict"]
    if v == "agree":
        dirac = {"status": status, "via": "through gorge", "why": why}
    elif v == "dirac-diverges":
        dirac = {"status": "incomplete", "via": "not checked", "why": "plays differently from gorge, so only a test in dirac itself can say who is right: " + detail}
    elif v == "dirac-refuses":
        dirac = {"status": "unsupported", "via": "not played", "why": detail}
    elif v == "harness" and detail.startswith(("no start for:", "layout:", "start:")):
        dirac = {"status": "unsupported", "via": "not played", "why": detail}
    elif v == "harness" and detail.startswith(("gorge runner:", "replay")):
        dirac = {"status": "incomplete", "via": "not played", "why": detail}
    else:
        dirac = {"status": "runner error", "via": "not played", "why": f"{v}: {detail}"}
        if not r.get("gorge_ran"):
            gorge = dict(dirac)
    return {"gorge": gorge, "dirac": dirac}


AGREE = {"agree": "same", "dirac-diverges": "differs", "dirac-refuses": "dirac refuses", "harness": "not compared"}


def go_results(claims, tree, out, open_only):
    """{assertion: {engine: ...}} for what a Go test checks. open_only: just those with an open issue, all a base is asked about."""
    by_package, res = {}, {}
    for a in assertions(claims):
        if "test" in a and (a.get("issue") or not open_only):
            by_package.setdefault(a["package"], []).append(a)
    for package, rows in by_package.items():
        tops = "|".join(sorted({a["test"].split("/")[0] for a in rows}))
        log = out / f"go-{package.removeprefix('./').replace('/', '-')}.log"
        rc, text = run_go_tests(tree, package, log, pattern=f"^({tops})$", verbose=True)
        blocks = test_blocks(text)
        for a in rows:
            result, said = blocks.get(a["test"], (None, ""))
            if result == "FAIL":
                # a parent's own words are its subtests'
                said = said or "; ".join(t for n, (g, t) in blocks.items() if g == "FAIL" and n.startswith(a["test"] + "/"))
            crashed = result is None and rc != 0
            status = {"PASS": "passed", "FAIL": "contradicted"}.get(result, "runner error" if crashed else "incomplete")
            why = {"PASS": "", "FAIL": said, "SKIP": f"skipped: {said}"}.get(result, f"did not run, see {log}")
            res[a["key"]] = {e: {"status": status, "via": "Go test", "why": why} for e in a["engines"]}
    return res


def observe(tree, claims, out, source=None):
    """Everything the tree does: {"claims": {assertion: ...}, "imported": {case: result}}.

    source: the tree whose "engine:" scenarios are played, so that a base plays the candidate's files."""
    source = source or tree
    out.mkdir(parents=True)
    binary = build(tree, out)
    write_cases(claims, source, out / "cases")
    rows, menu = (bridge(tree, binary, out / "cases", out / name, auto) for name, auto in (("claims", False), ("claims-autopay", True)))
    seen = {}
    for case, r in rows.items():
        file, name = case.split("#", 1)
        if not name.startswith("whole:"):
            seen[f"{file.rsplit('.', 2)[0]}/{name}"] = {**read(r), "file": file}
    for a in assertions(claims):
        if a["key"] in seen and "scenario" in a:
            whole = f"{seen[a['key']].pop('file')}#whole:{a['scenario']}"
            seen[a["key"]]["agreement"] = AGREE[rows[whole]["verdict"]]
            m = menu[whole]
            seen[a["key"]]["bot"] = "offered" if m["verdict"] == "agree" else f"not shown: {AGREE[m['verdict']]}"
    seen.update(go_results(claims, tree, out, open_only=source != tree))
    imported = {}
    for n, root in IMPORTED.items():
        rows = bridge(tree, binary, root, out / n)
        if not rows:
            raise RunnerError(f"no scenarios in {root}")
        imported |= {f"{n}/{case}": r for case, r in rows.items()}
    return {"claims": seen, "imported": imported}


# ---- the verdict -----------------------------------------------------------

def same(a, b):
    return b is not None and (a["status"], a["why"]) == (b["status"], b["why"])


def judge(claims, bad, head, base):
    """(failures, known, notes) as lines. bad is weakened()'s; base is None when there is none to compare with."""
    new, old, notes = [], [], []
    for a in assertions(claims):
        key = a["key"]
        if key in bad:
            new.append(f"{key}: {bad[key]}")
        got = head["claims"].get(key)
        if got is None:
            if key not in bad:
                new.append(f"{key}: no result")
            continue
        engines = a.get("engines", ENGINES)
        for e in engines:
            r = got[e]
            if r["status"] == "passed":
                continue
            line = f"{key}: {e} {r['status']} ({r['via']}): {' '.join(r['why'].split())[:300]}"
            before = base and base["claims"].get(key, {}).get(e)
            if r["status"] == "runner error" or not a.get("issue"):
                new.append(line)
            elif same(r, before):
                old.append(f"{line}  [open: {a['issue']}]")
            elif base is None:
                new.append(f"{line}  [open: {a['issue']}; no base to show it is not new]")
            else:
                new.append(f"{line}  [open: {a['issue']}, but the base differs: {before['status'] + ' ' + before['why'][:120] if before else 'no result'}]")
        # past the asserted step, or on the bots' menu: nobody has reviewed it, but it must not get worse
        before = base["claims"].get(key, {}) if base else {}
        for what, good in (("agreement", "same"), ("bot", "offered")):
            if before.get(what) == good and got.get(what) != good:
                new.append(f"{key}: {what} over the whole scenario was {good!r} on the base, now {got.get(what)!r}")
        if a.get("issue") and all(got[e]["status"] == "passed" for e in engines):
            notes.append(f"{key} now passes: take its open issue out of claims.json ({a['issue']})")
    for case, r in head["imported"].items() if base else ():
        b = base["imported"][case]
        fails, before = ([x.get(k) or [] for k in ("gorge_fails", "gorge_orig_fails")] for x in (r, b))
        if fails != before and any(fails):
            new.append(f"{case}: gorge now fails differently from the base: {' '.join(str((fails[0] or fails[1])[0]).split())[:200]}")
        elif b["verdict"] == "dirac-refuses" and r["verdict"] == "harness" and r.get("detail", "").startswith("gorge runner: "):
            # gorge could not follow the script, before dirac was asked to play: the base met the refusal first. Any other
            # harness detail (the starts differ, another game came out) can be dirac's fault.
            notes.append(f"{case}: dirac no longer refuses this card; the test can't follow it: {r['detail'][:160]}")
        elif r["verdict"] != b["verdict"] and r["verdict"] != "agree":
            new.append(f"{case}: gorge and dirac: {AGREE[b['verdict']]} on the base, now {AGREE[r['verdict']]}: {r.get('detail', '')[:200]}")
        elif r["verdict"] != "agree" and r.get("detail") != b.get("detail"):
            notes.append(f"{case}: gorge and dirac: {AGREE[r['verdict']]}, as on the base but in another way: {r.get('detail', '')[:200]}")
    return new, old, notes


def verified(claim, bad, head):
    """A claim is verified when every assertion passed, as reviewed, in every engine it is about."""
    return all(a["key"] not in bad and all(head["claims"].get(a["key"], {}).get(e, {}).get("status") == "passed" for e in a.get("engines", ENGINES))
               for a in claim["assertions"])


def write_report(claims, bad, head, path):
    with open(path, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow("assertion role verified_claim gorge gorge_seen dirac dirac_seen agreement bot_menu why".split())
        for c in claims:
            for a in c["assertions"]:
                r = head["claims"].get(a["key"], {})
                g, d = (r.get(e, {"status": "-", "via": "-", "why": ""}) for e in ENGINES)
                w.writerow([a["key"], a["role"], "yes" if verified(c, bad, head) else "no", g["status"], g["via"], d["status"], d["via"],
                            r.get("agreement", "-"), r.get("bot", "not checked"), " ".join((bad.get(a["key"]) or g["why"] or d["why"]).split())[:300]])


def compare(gorge, base_tree, out, claims):
    """Runs both trees; (failures, known, notes, claims verified). base_tree may be None."""
    bad = weakened(claims, gorge)
    head = observe(gorge, claims, out / "head")
    base = observe(base_tree, claims, out / "base", source=gorge) if base_tree else None
    write_report(claims, bad, head, out / "report.tsv")
    new, old, notes = judge(claims, bad, head, base)
    return new, old, notes, sum(verified(c, bad, head) for c in claims)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("gorge", type=Path, help="the engine checkout to check, with its card data")
    p.add_argument("--base", type=Path, help="the base's checkout, with its card data; without it every open issue counts as a failure")
    p.add_argument("--out", type=Path, help="a new folder for the full results (default: a temporary one)")
    p.add_argument("--claim", action="append", help="only this claim")
    a = p.parse_args(argv)
    out = (a.out or Path(tempfile.mkdtemp(prefix="card-behaviour-"))).resolve()
    try:
        claims = [c for c in load_claims() if not a.claim or c["id"] in a.claim]
        if not claims:
            raise RunnerError("no such claim")
        for name, tree in (("head", a.gorge), ("base", a.base)):
            if tree:
                rev = subprocess.run(["git", "describe", "--always", "--dirty", "--abbrev=10"], cwd=tree, capture_output=True, text=True).stdout.strip()
                print(f"card_behaviour: {name} {rev}")
        new, old, notes, good = compare(a.gorge.resolve(), a.base and a.base.resolve(), out, claims)
        notes += [] if a.claim else dropped(claims)
    except (RunnerError, OSError, ValueError, KeyError) as e:
        print(f"card_behaviour: could not run: {e!r}", file=sys.stderr)
        return 2
    for title, lines in (("OPEN ISSUES, THE SAME ON THE BASE", old), ("FAILURES", new), ("NOTES", notes)):
        if lines:
            print(f"{title}:", *lines, sep="\n  ")
    print(f"card_behaviour: {'FAIL' if new else 'PASS'}: {good} of {len(claims)} claims verified, {len(new)} failures, {len(old)} open; {out}/report.tsv")
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main())
