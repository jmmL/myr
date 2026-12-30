#!/bin/bash
# Exp 302: ORGANIC_LEANROW=1 (each self-play decision encoded once, not three times), on 301's box with 302's Linux engine.
# Exp 303: SWITCH=ORGANIC_AVX512 ORGANIC_LEANROW=1 (the network on 512-bit vectors), the same with 303's engine.
#   bench   any machine, 3 to 5 min: self-play alone with the switch off and on. Exit 0 only if every row is the same and
#           "on" is at least 1.05x as fast -> $O/bench.json. A session can run it first and choose the switch by it.
#   test    Kaggle GPU, about 25 min: the same rows with the switch off and on, then 301's trainer from J2 with the switch
#           on, off, on, off (4 updates each) -> $O/test.json. Needs the box built with ENGINE=.../engine302.
set -euo pipefail
cd "$(dirname "$0")/.."
SWITCH=${SWITCH:-ORGANIC_LEANROW}
case $SWITCH in ORGANIC_LEANROW) D=302-lean-row MIN=1.05 ;; ORGANIC_AVX512) D=303-avx512 MIN=1.03 ;; *) exit 2 ;; esac   # MIN: whole update, on against off
O=${O:-organic/runs/$D/test}
J2=organic/runs/239-mh3-joint/J2/final
MH3=draft-zero/data/gorge-mh3/pool.tsv
FDN=draft-zero/data/gorge/pool.tsv
PY=${PY:-draft-zero/.venv/bin/python}
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1 ORGANIC_GONET=vec CORES=${CORES:-4}

bench() {
  rm -rf "$O"; mkdir -p "$O"
  for k in off1 on1 off2 on2; do
    case $k in on*) l=1 ;; *) l=0 ;; esac
    env $SWITCH=$l $PY organic/bench_302.py $J2.orgw $MH3 $FDN --rounds "${ROUNDS:-1000}" | tee "$O/bench_$k.log"
  done
  $PY - "$O" "$SWITCH" <<'PYEOF'
import json, sys
from pathlib import Path
o = Path(sys.argv[1])
b = {k: json.loads([x for x in (o / f"bench_{k}.log").read_text().splitlines() if x.startswith("{")][-1]) for k in ("off1", "on1", "off2", "on2")}
v = {k: x["rows_a_second"] for k, x in b.items()}
cpu = next((x.split(":")[1].strip() for x in open("/proc/cpuinfo") if x.startswith("model name")), "")
out = {"switch": sys.argv[2], "same rows": len({x["hash"] for x in b.values()}) == 1, "rows compared": b["on1"]["rows_hashed"],
       "self-play alone, on / off": round((v["on1"] + v["on2"]) / (v["off1"] + v["off2"]), 3), "rows a second": v, "cpu": cpu}
(o / "bench.json").write_text(json.dumps(out, indent=1)); print("[302] bench:", json.dumps(out), flush=True)
sys.exit(0 if out["same rows"] and out["self-play alone, on / off"] >= 1.05 else 1)
PYEOF
}

case "${1:-}" in
bench) bench ;;
test)
  bench || true   # the test's own checks read the same numbers
  for k in on1 off1 on2 off2; do
    case $k in on*) l=1 ;; *) l=0 ;; esac
    env $SWITCH=$l BASE=$O/$k IN=/nonexistent STEPS=large HOURS=0.3 UPDATES=${UPDATES:-4} bash organic/run_301.sh train
  done
  $PY - "$O" "$MIN" <<'PYEOF'
import json, sys
from pathlib import Path
from statistics import mean
o = Path(sys.argv[1])
b = {p.stem[6:]: json.loads([x for x in p.read_text().splitlines() if x.startswith("{")][-1]) for p in sorted(o.glob("bench_*.log"))}
t = {k: [json.loads(x) for x in open(o / k / "K/log.jsonl") if x.startswith('{"update"')] for k in ("on1", "off1", "on2", "off2")}
both = lambda f, k: mean(f(k + n) for n in "12")
rows = lambda k: b[k]["rows_a_second"]
# from the end of the first update to the end of the last
sec = lambda k: 3600 * (t[k][-1]["wall_h"] - t[k][0]["wall_h"]) / (len(t[k]) - 1)
part = lambda key: {k: round(mean(r[key] for r in v[1:]), 4) for k, v in t.items()}
out = {"same rows": len({x["hash"] for x in b.values()}) == 1, "rows compared": b["on1"]["rows_hashed"],
       "self-play alone, on / off": round(both(rows, "on") / both(rows, "off"), 3), "rows a second": {k: rows(k) for k in b},
       "whole update, off / on": round(both(sec, "off") / both(sec, "on"), 3), "seconds an update": {k: round(sec(k), 1) for k in t},
       **{k: part(k) for k in ("wait_s", "train_s", "rows", "kl", "entropy", "v_loss")}, "engine": t["on1"][0].get("build")}
near = lambda k, tol: abs(mean(out[k][f"on{n}"] for n in "12") / mean(out[k][f"off{n}"] for n in "12") - 1) < tol
out["checks"] = {"same rows": out["same rows"], "rows an update within 5%": near("rows", .05), "entropy within 5%": near("entropy", .05),
                 f"whole update at least {sys.argv[2]}x": out["whole update, off / on"] >= float(sys.argv[2])}
out["pass"] = all(out["checks"].values())
(o / "test.json").write_text(json.dumps(out, indent=1)); print("[302] test:", json.dumps(out), flush=True)
sys.exit(0 if out["pass"] else 1)
PYEOF
  ;;
*) echo "usage: run_302.sh bench|test" >&2; exit 2 ;;
esac
