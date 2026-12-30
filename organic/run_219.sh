#!/bin/bash
# Exp 219 (experiments/2026-12-19_219_per-card-vector-dropout.md): a7's recipe with the learned per-card vector left
# out for a random 30% of cards, re-drawn every update (train_a4 --id-drop). Control K = 197's C2 at update 40 (a7,
# the same recipe, seed and update count, no dropout), reused, not retrained.
#   smoke  2 updates x 200 games of arm D: prints kl, rows, value-target mean, |advantage|, cards dropped per update
#   train  arm D: 41 updates x 2,000 games from a7 (as 201's arm Z ran on the Mac: 128 slots, 16 length chunks)
#   eval   D vs K, 20,000 held-out pairs (seed 21901); with every per-card vector zeroed: D0 vs K0, D0 vs D, K0 vs K,
#          10,000 pairs each (seed 21902); result.json (keep rule: section 1 of the report)
# Run by the queue only (heavy_guard).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-draft-zero/.venv/bin/python}
BASE=${BASE:-organic/runs/219-id-dropout}
A7PT=organic/runs/170-retrain-corrected/pick/final.pt
K=${K_CKPT:-organic/runs/197-depth-clean/kaggle/mtg-rl-197-train/out/organic/runs/197-depth-clean/C2/ckpt/u00040.pt}
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
DROP=${DROP:-0.3}

train() {  # run-dir updates games hours
  export ORGANIC_LIB=${TRAIN_LIB:-organic/liborganic-173b.dylib}   # the build a7 and 197's C2 trained on
  mkdir -p "$1"
  CORES=$N $PY organic/train_a4.py --run "$1" --init $A7PT --init-go ${A7PT%.pt}.orgw \
    --games "$3" --slots ${SLOTS:-128} --vf 1.0 --lam 0.95 --epochs 2 --ent 0.01 --len-chunks ${LEN_CHUNKS:-16} \
    --eval-every 5 --eval-pairs 300 --eval-seed 19701 --plateau 100000 --updates "$2" \
    --hours "$4" --cpu-hours ${CPU_HOURS:-60} --collectors 1 --lr 7.5e-5 --seed ${SEED:-19700} --id-drop $DROP
  [ -f "$1/final.pt" ] || { echo "[219] $1 has no final.pt" >&2; exit 1; }
}

case "${1:-}" in
smoke)
  rm -rf "$BASE/smoke"
  train "$BASE/smoke/D" 2 200 0.4
  $PY - "$BASE/smoke/D/log.jsonl" <<'PYEOF'
import json, sys
for l in open(sys.argv[1]):
    r = json.loads(l)
    if "update" in r and "rows" in r:
        print("[219] smoke", {k: (round(r[k], 4) if isinstance(r[k], float) else r[k]) for k in
              ("update", "rows", "kl", "kl_stop", "epochs_done", "ret_mean", "adv_abs", "land_drop", "id_dropped",
               "wait_s", "train_s") if k in r}, flush=True)
        assert r.get("id_dropped", 0) > 0, "no per-card vector was dropped"
PYEOF
  ;;
train)
  train "$BASE/D" ${UPDATES:-41} ${GAMES:-2000} ${HOURS:-4} ;;
eval)
  [ -f "$K" ] || { echo "[219] arm K checkpoint missing: $K" >&2; exit 1; }
  E=$BASE/eval; mkdir -p "$E"
  cp "$BASE/D/final.pt" "$E/D.pt"; cp "$K" "$E/K.pt"
  $PY organic/ids_219.py zero "$E/D.pt" "$E/D0.pt"
  $PY organic/ids_219.py zero "$E/K.pt" "$E/K0.pt"
  P1=${PAIRS:-20000}; P2=${PAIRS0:-10000}
  CORES=$N bash organic/raw_match.sh d_k   "$E/D.pt"  "$E/K.pt"  $P1 21901 "$E"
  CORES=$N bash organic/raw_match.sh d0_k0 "$E/D0.pt" "$E/K0.pt" $P2 21902 "$E"
  CORES=$N bash organic/raw_match.sh d0_d  "$E/D0.pt" "$E/D.pt"  $P2 21902 "$E"
  CORES=$N bash organic/raw_match.sh k0_k  "$E/K0.pt" "$E/K.pt"  $P2 21902 "$E"
  $PY - "$E" <<'PYEOF'
import json, sys
from pathlib import Path
e = Path(sys.argv[1])
r = {t: json.loads((e / f"{t}_s{s}.json").read_text()) for t, s in
     (("d_k", 21901), ("d0_k0", 21902), ("d0_d", 21902), ("k0_k", 21902))}
low = lambda x: x["score"] - x["ci95"]
fdn_ok = r["d_k"]["score"] >= 0.495 and low(r["d_k"]) > 0.487
less_reliant = low(r["d0_k0"]) > 0.500
res = {"matches": r, "fdn_non_inferior": fdn_ok, "plays_better_without_vectors": less_reliant,
       "pass": int(fdn_ok and less_reliant),
       "rule": "keep: D vs K >= 0.495 with low end > 0.487, and D0 vs K0 low end > 0.500"}
(e / "result.json").write_text(json.dumps(res, indent=1))
for t, x in r.items():
    print(f"[219] {t}: {x['score']:.4f} +- {x['ci95']:.4f} ({x['pairs']} pairs)")
print("[219] result:", json.dumps({k: res[k] for k in ("fdn_non_inferior", "plays_better_without_vectors", "pass")}), flush=True)
PYEOF
  ;;
*) echo "usage: run_219.sh smoke|train|eval" >&2; exit 2 ;;
esac
