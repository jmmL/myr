#!/bin/bash
# Exp 332 on the Mac's GPU: does the learner go faster with its gradients added in a few joined operations (--few-ops,
# no compiling) and the lookup tables' gradients taken by row (--embed-select)? One batch of MH3 games by the MH3 bot's
# network, 327's settings (4,096-row steps, 8 length groups, rows on the GPU), one pass an arm.
#   bench   one uncounted run, then now / fused / few four times in a turning order -> $BASE/mac/summary.json. About 8 min.
#     now    as Mac training runs today (327)       fused  + --fused-adam       few  fused + --few-ops --embed-select
# Every arm must report the same losses (within 0.1%, else exit 6). Run by the queue only, alone on the Mac (exclusive, timing-sensitive).
set -uo pipefail
cd "$(dirname "$0")/.."
[ "${1:-}" = bench ] || { echo "usage: run_332.sh bench" >&2; exit 2; }
PY=${PY:-draft-zero/.venv/bin/python}
BASE=${BASE:-organic/runs/332-few-ops}; OUT=$BASE/mac
NET=${NET:-organic/runs/301-mh3-joint-more/K2/final.pt}
POOL=draft-zero/data/gorge-mh3/pool.tsv
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-305.dylib} ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1
if [ "$(uname)" = Darwin ]; then export ORGANIC_GONET=vecblas VECLIB_MAXIMUM_THREADS=1; else export ORGANIC_GONET=vec; fi
N=${CORES:-3}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
[ -f "$NET" ] || { echo "[332] no network at $NET" >&2; exit 3; }
[ -d "$OUT" ] && mv "$OUT" "$OUT.old.$(date +%s)"
mkdir -p "$OUT"
cp "$NET" "$OUT/net.pt"
if [ -n "${NET_GO:-}" ]; then cp "$NET_GO" "$OUT/net.orgw"; else $PY organic/export_go.py "$OUT/net.pt" > "$OUT/export.log" 2>&1; fi || { tail -5 "$OUT/export.log" >&2; exit 4; }
$PY organic/bench_train.py collect "$OUT/batch.npz" --ckpt "$OUT/net.pt" --go "$OUT/net.orgw" --deck-pool "$POOL" --games "${GAMES:-1000}" \
  --slots "${SLOTS:-256}" --go-threads "$N" > "$OUT/collect.log" 2>&1 || { tail -5 "$OUT/collect.log" >&2; exit 4; }
tail -1 "$OUT/collect.log"
rc=0
arm() {  # name, number
  local log="$OUT/$1.$2.log" x=()
  case $1 in *fused) x=(--fused-adam) ;; *few) x=(--fused-adam --few-ops --embed-select) ;; esac
  $PY organic/bench_train.py time "$OUT/batch.npz" --device "${DEV:-mps}" --ckpt "$OUT/net.pt" --deck-pool "$POOL" --minibatch 4096 --epochs 1 \
    --vf 1.0 --lr 3e-4 --len-chunks 8 --data-device --chunk-backward --nb-copies --sdpa --breakdown 0 --tag "$1" \
    ${x[@]+"${x[@]}"} > "$log" 2>&1 || { rc=5; echo "[332] $1 $2 failed" >&2; tail -5 "$log" >&2; }
  grep '^{"device"' "$log" | cut -c1-200
}
arm warm-few 0   # not counted: file cache and shader compiles
i=0
for t in ${ORDER:-now fused few  few now fused  fused few now  now few fused}; do
  i=$((i + 1)); arm "$t" $i
  grep -h '^{"device"' "$OUT/$t.$i.log" >> "$OUT/arms.jsonl"
done
$PY - "$OUT" <<'PYEOF' || rc=6
import json, statistics as s, sys
from pathlib import Path
out = Path(sys.argv[1])
by = {}
for line in (out / "arms.jsonl").read_text().splitlines():
    r = json.loads(line)
    by.setdefault(r["tag"], []).append(r)
res = {t: {"wall_s": [r["wall_s"] for r in rs], "mean_s": s.mean(r["wall_s"] for r in rs), "check": rs[0]["check"], "rows": rs[0]["rows"],
           "cpu_s": [r["cpu_s"] for r in rs], "peak_dev_gb": rs[0].get("peak_dev_alloc_gb")} for t, rs in by.items()}
for t in ("fused", "few"):
    a, b = res["now"]["wall_s"], res[t]["wall_s"]
    res[t]["times_as_fast"] = round(res["now"]["mean_s"] / res[t]["mean_s"], 3)
    res[t]["by_turn"] = [round(x / y, 3) for x, y in zip(a, b)]
res["same_losses"] = all(abs(r["check"][k] - by["now"][0]["check"][k]) <= max(1e-3 * abs(by["now"][0]["check"][k]), 2e-4)
                         for rs in by.values() for r in rs for k in r["check"])   # printed to 4 decimals
(out / "summary.json").write_text(json.dumps(res, indent=1))
print(json.dumps(res, indent=1))
sys.exit(0 if res["same_losses"] else "[332] the arms' losses differ")
PYEOF
rm -f "$OUT/batch.npz" "$OUT/net.pt" "$OUT/net.orgw"
exit $rc
