"""Exp 298: did two libraries play the same games? Compares the move traces run_298.sh `same` wrote (ref = 248c, new = 298).
MH3 deals only the new library played are the card pairs the old one refused: counted, not a difference. Pairs in which the
old library crashed are left out and listed. A deal only the old library played (so also a crash of the new one), or any
other move, end or winner, fails.
  python organic/same_298.py DIR MH3_PAIRS
  python organic/same_298.py --crashes OLD NEW   # 248's crashed pairs again: fails if the new library crashed at all
  python organic/same_298.py --oracle BASE.log NEW.log  # go test -v logs: fails on any failure BASE doesn't have, or if NEW stopped early"""
import json
import re
import sys
from pathlib import Path

from parity_245 import compare_traces, load_trace


def crashes(old, new) -> bool:
    r = {k: json.loads((Path(d) / "result.json").read_text()) for k, d in (("old", old), ("new", new))}
    for k, x in r.items():
        print(f"{k} library: {x['panics']} of {x['games']} games crashed")
    ok = r["new"]["panics"] == 0 and r["new"]["games"] == r["old"]["games"] > 0
    print("PASS" if ok else "FAIL: the new library must play every game without a crash")
    return ok


def oracle(base, new) -> bool:
    def read(f):
        r, early = {}, False
        for x in Path(f).open(errors="replace"):
            m = re.match(r"\s*--- (PASS|FAIL|SKIP): (\S+)", x)
            if m:
                r[m[2]] = m[1]
            early |= x.startswith("panic:")
        return r, early
    (b, be), (n, ne) = read(base), read(new)
    fails = lambda r: {t for t, v in r.items() if v == "FAIL"}
    bad = sorted(fails(n) - fails(b))
    print(json.dumps({"base": {"tests": len(b), "failed": len(fails(b)), "stopped_early": be}, "new": {"tests": len(n), "failed": len(fails(n)), "stopped_early": ne},
                      "new_failures": len(bad), "fixed": sorted(fails(b) - fails(n)), "not_run_in_new": len(set(b) - set(n))}))
    for t in bad:
        print(f"NEW FAILURE {t} (base: {b.get(t, 'not run')})")
    ok = not bad and not ne and not set(b) - set(n) and len(n) > 0
    print("PASS" if ok else "FAIL")
    return ok


def chunks(d: Path):
    """A search_248.py run cut into chunks, numbered through: ({deal: trace}, deals played but without a trace = crashed or
    over the move limit, pairs covered)."""
    out, lost, n = {}, set(), 0
    for f in sorted(d.glob("c[0-9]*.json")):
        r = json.loads(f.read_text())
        tr = load_trace(d / "trace" / f"{f.stem}.jsonl")
        out.update({2 * r["chunk"] + k: v for k, v in tr.items()})
        lost |= {2 * (r["chunk"] + k) + g for k, x in enumerate(r["pairs"]) if x is not None for g in (0, 1) if 2 * k + g not in tr}
        n += len(r["pairs"])
    return out, lost, n


def same(d: Path, pairs: int) -> bool:
    res, ok = {}, True
    for name in ("a8 FDN", "J2 MH3"):
        if name == "a8 FDN":
            r, n, lost_r, lost_n = load_trace(d / "a8_ref.jsonl"), load_trace(d / "a8_new.jsonl"), set(), set()
        else:
            (r, lost_r, nr), (n, lost_n, nn) = chunks(d / "mh3-ref"), chunks(d / "mh3-new")
            if (nr, nn) != (pairs, pairs):
                print(f"{name}: only {nr} and {nn} of {pairs} pairs were dealt")
                ok = False
        out = {x // 2 for x in lost_r}
        r, n = ({k: v for k, v in t.items() if k // 2 not in out} for t in (r, n))
        extra = sorted(set(n) - set(r))
        c = compare_traces(r, {k: v for k, v in n.items() if k in r})
        c.update(newly_playable=len(extra), old_crashed_pairs=sorted(out), new_crashed_deals=sorted(lost_n))
        c["ok"] = c["compared"] > 0 and not c["differing"] and not c["missing"] and not lost_n and (not extra or "MH3" in name)
        ok &= c["ok"]
        res[name] = c
        print(f"{name}: {c['compared']} games compared, {c['differing']} differ, {len(c['missing'])} missing, {len(extra)} only on the new "
              f"library; left out, the old one crashed: pairs {sorted(out)}; the new one crashed: deals {sorted(lost_n)}")
    (d / "same.json").write_text(json.dumps(res, indent=1))
    return ok


if __name__ == "__main__":
    a = sys.argv[1:]
    sys.exit(0 if (crashes(*a[1:]) if a[0] == "--crashes" else oracle(*a[1:]) if a[0] == "--oracle" else same(Path(a[0]), int(a[1]))) else 1)
