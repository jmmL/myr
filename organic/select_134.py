"""Exp 134: choose the bundle's components from the screens, by the rules set in the 134 report before launch.

  python organic/select_134.py

- Opening model: among the 144 part A arms evaluated against a6 on the same deals (S117 = 117's a5-fitted models on
  a6, B = refitted on a6 games, F = refitted with the possible-hands block), keep those whose paired score vs a6 has
  its 95% low end above 0.502, and take the highest point estimate. None passes: no opening model.
- Unbiased dealer: in if its no-harm check (a6 + fixed dealer vs a6 + old dealer, 200 pairs) scored >= 0.495.

Writes organic/runs/134-bundle-candidate/components.json with n_components (the queue's gate for the deciding match:
with no component the bundle is a6 itself and the match is skipped).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "organic"))
from exp_queue import aggregate_playout_jsonl  # noqa: E402

R117 = "organic/runs/117-mulligan-and-bottoming"
R144 = "organic/runs/144-remaining-library"
OPENERS = {  # arm -> (opening model, bottoming model)
    "S117": (f"{R117}/open_fit/open_p12.json", f"{R117}/bottom_fit/bottom_p12.json"),
    "B": (f"{R144}/fit_B/open_p12.json", f"{R117}/bottom_fit/bottom_p12.json"),
    "F": (f"{R144}/fit_F/open_p12.json", f"{R117}/bottom_fit/bottom_p12.json"),
}


def main():
    cmp = json.loads((ROOT / R144 / "eval/compare_s21441.json").read_text())
    ok = {k: v for k, v in cmp["arms"].items()
          if k in OPENERS and v["low95"] > 0.502 and not v.get("warning") and not v.get("unchanged_mismatch")}
    opener = max(ok, key=lambda k: ok[k]["paired_diff_score"]) if ok else None
    dealer = aggregate_playout_jsonl("organic/runs/134-bundle-candidate/dealer/dealer_p*_s21341.jsonl", ROOT)
    unbiased = dealer["score"] >= 0.495
    comp = {"opener_arm": opener,
            "open_net": OPENERS[opener][0] if opener else None,
            "bottom_net": OPENERS[opener][1] if opener else None,
            "unbiased_deal": bool(unbiased),
            "n_components": int(opener is not None) + int(unbiased),
            "evidence": {"openers": cmp["arms"], "dealer": dealer}}
    out = ROOT / "organic/runs/134-bundle-candidate/components.json"
    out.write_text(json.dumps(comp, indent=1))
    print(json.dumps(comp), flush=True)


if __name__ == "__main__":
    main()
