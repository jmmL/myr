"""Exp 313: which network gets the MH3 opening rules, and whether the fitted rules are used (organic/run_313.sh).

  net    prints k2 or j2: 311's winner, read from its result files by 311's own keep rule. Stops while 311 is undecided.
  rules  --dir D: the rules are used only if they beat the same network without rules (95% low end above 0.50, exp 305's
         rule). Writes D/rules.json; a passing rule is copied to D/open_rule_<checksum>.json, because the matches compare
         settings by name, not by content.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

BOTTOM_RULE = "organic/runs/200-mulligan/bottom_fit/bottom_rule.json"   # the network's own opinion of each hand: nothing to fit


def winner(d311: Path) -> str:
    """311 keeps K2 if it won on MH3 (at either look), passed on Foundations and wasn't too slow; otherwise J2 stays."""
    looks = [json.loads(f.read_text()) for n in (600, 1200) if (f := d311 / f"result_mh3{n}.json").exists()]
    if not looks or looks[-1]["verdict"] == "play on":
        raise SystemExit(f"311 has no MH3 verdict yet under {d311}")
    if looks[-1]["verdict"] == "no verdict":   # crashes, stopped games or refused pairs over 311's limits
        raise SystemExit(f"311's MH3 match gave no verdict: {looks[-1]['looks'][-1]['no_verdict']}")
    if looks[-1]["verdict"] != "win" or looks[-1]["too_slow"]:
        return "j2"
    f = d311 / "result_fdn.json"
    if not f.exists():
        raise SystemExit("301's network won on MH3; its Foundations check isn't in yet")
    r = json.loads(f.read_text())
    if r["verdict"] == "no verdict":
        raise SystemExit(f"311's Foundations check gave no verdict: {r['no_verdict']}")
    return "k2" if r["verdict"] == "pass" else "j2"


def rules(d: Path, net: Path) -> dict:
    r = json.loads((d / "open_eval.json").read_text())
    use = bool(r["low"] > 0.5)
    out = {"use": use, "net": str(net), "net_sha256": hashlib.sha256(net.read_bytes()).hexdigest(),
           "deck_pool": r["deck_pool"], "open_rule": "", "bottom_rule": "",
           "check": {k: r[k] for k in ("pairs", "refused_pairs", "score", "ci95", "low", "redraw_share", "unchanged_mismatch")}}
    if use:
        src = d / "open_fit/open_rule.json"
        dst = d / f"open_rule_{hashlib.sha256(src.read_bytes()).hexdigest()[:12]}.json"
        shutil.copy(src, dst)
        out.update(open_rule=str(dst), bottom_rule=BOTTOM_RULE)
    (d / "rules.json").write_text(json.dumps(out, indent=1))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("mode", choices=["net", "rules"])
    ap.add_argument("--dir311", type=Path, default=Path("organic/runs/311-mh3-bot-match"))
    ap.add_argument("--dir", type=Path)
    ap.add_argument("--net", type=Path)
    a = ap.parse_args()
    if a.mode == "net":
        print(winner(a.dir311))
    else:
        print(json.dumps(rules(a.dir, a.net)))


if __name__ == "__main__":
    sys.exit(main())
