#!/bin/bash
# Exp 239: joint FDN+MH3 training continued from 234's MH3 specialist (M2/final.pt), to win back the FDN it lost (234:
# final vs A-x-fbm on FDN 0.466) while MH3 keeps improving past 150k games (234's curve was still rising).
#   smoke   2 updates x 200 games (half MH3, half FDN) from M2
#   train1  100 updates x 2,000 games (1,000 MH3 + 1,000 FDN; 221 J-eq's mix) into J1 (~4 h)
#   train2  100 more updates from J1's last checkpoint (optimizer state included) into J2 (~4 h); 8 h job rule
#   eval    J1 and J2 final vs M2 on MH3 held-out and on FDN held-out (2,000 pairs each); J2 final vs A-x-fbm on FDN
#           (10,000 pairs, exp 241) and vs a7 (a7-x-fbm, 20,000 pairs: the Foundations pass mark); A-x-fbm vs a7-x-fbm on MH3, neither MH3-trained (2,000 pairs, exp 241)
# Run by the queue only (heavy_guard).
set -euo pipefail
cd "$(dirname "$0")/.."
PY_GIVEN=${PY:-}
PY=${PY:-draft-zero/.venv/bin/python}
BASE=${BASE:-organic/runs/239-mh3-joint}
M2=organic/runs/234-mh3-adaptation/M2/final.pt
A=organic/runs/228-mh3-pool/A-x-fbm/final.pt
A7FB=organic/runs/217-set-census/a7-fdnblb/final.pt   # a7 padded to fdnblb (217); padded on to MH3 in eval (exp 241)
A7X=$BASE/a7-x-fbm/final.pt
MH3=draft-zero/data/gorge-mh3/pool.tsv
FDN=draft-zero/data/gorge/pool.tsv
# lib 239 = gorge claude/239-fresh 29cf4b0607: MH3 rules fixes to 21 Dec + 245-unify + 284b (organic/build_239.sh)
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-239.dylib} ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1
export ORGANIC_GONET=${ORGANIC_GONET:-go}   # the old Go forward, as on 228b: the learner is the limit, not collection
N=${CORES:-8}; N=${N%.*}; [ "$N" -lt 1 ] && N=1
mkdir -p "$BASE"

# exp 244: once 244-smoke has passed (same update maths checked on M2; peak measured), train with 8 length chunks,
# per-chunk backward, malloc relief and a light memory trace. Same numbers, less memory, ~1.5x learner speed.
X244=(); LC=${LEN_CHUNKS:-32}
if [ -f organic/runs/244-trainer-memory/PASS ] && [ -z "${NO_244:-}" ]; then
  X244=(--chunk-backward --malloc-relief --lean-rows --mem-trace 2); LC=${LEN_CHUNKS:-8}
  # the python the smoke passed on (torch 2.16 venv: ~1.3x faster learner than 2.15 in exp 250), unless PY was given
  [ -z "$PY_GIVEN" ] && [ -s organic/runs/244-trainer-memory/PASS_PY ] && [ -x "$(cat organic/runs/244-trainer-memory/PASS_PY)" ] \
    && PY=$(cat organic/runs/244-trainer-memory/PASS_PY)
  echo "[239] 244 settings on: chunks $LC, ${X244[*]}, python $PY" >&2
fi

# exp 273 stage 1: with the 244 settings on, move to 250's fastest validated learner (t216_b8all: torch 2.16 + fused
# Adam + non-blocking copies + SDPA attention; 250's full profile: 9,923 vs 4,585 rows/s, same losses).
# organic/adopt_273.py decides once (244 passed, 250's numbers, the 2.16 venv, a GPU parity check) and writes
# organic/runs/273-packed-learner/STAGE1 or STAGE1.declined. Off unless WITH_273=1 (22 Dec: 244-timing saw no gain from
# the three flags in the trainer, and +0.9 GB); PY=... keeps the given python. When
# 244's smoke passed on the 2.16 venv (PASS_PY above), PY is that python already and only the flags are added.
S273=organic/runs/273-packed-learner
V216=${V216:-organic/runs/250-resource-profile/venv216}
X273=()
stage1_273() {
  [ -f organic/runs/244-trainer-memory/PASS ] && [ -z "${NO_244:-}" ] && [ "${WITH_273:-}" = 1 ] && [ -z "${NO_273:-}" ] || return 0
  if [ ! -f $S273/STAGE1 ] && [ ! -f $S273/STAGE1.declined ]; then
    V216=$V216 $PY organic/adopt_273.py stage1 || echo "[239] adopt_273 errored: training on the 244 settings" >&2
  fi
  # the trainer must know the switches (a train_a4.py without them would fail on the first argument)
  if [ -f $S273/STAGE1 ] && [ -x $V216/bin/python ] && grep -q -- '"--fused-adam"' organic/train_a4.py; then
    X273=(--fused-adam --nb-copies --sdpa)
    [ -z "$PY_GIVEN" ] && PY=$V216/bin/python
    echo "[239] exp 273 stage 1 on: $($PY -c 'import torch; print(torch.__version__)') ${X273[*]}" >&2
  fi
}

train() {  # run-dir updates games hours init.pt
  mkdir -p "$1"
  CORES=$N $PY organic/train_a4.py --run "$1" --init "$5" --init-go "${5%.pt}.orgw" --deck-pool $MH3 \
    --deck-pool2 $FDN --share2 0.5 \
    --games "$3" --slots ${SLOTS:-128} --vf 1.0 --lam 0.95 --epochs 2 --ent 0.01 --len-chunks $LC ${X244[@]+"${X244[@]}"} ${X273[@]+"${X273[@]}"} \
    --eval-every 5 --ckpt-tail 1 --eval-pairs 300 --eval-seed 23904 --plateau 100000 --updates "$2" \
    --hours "$4" --cpu-hours ${CPU_HOURS:-40} --collectors 1 --lr 7.5e-5 --seed ${SEED:-23900} ${TRAIN_EXTRA:-}  # TRAIN_EXTRA: run_239k.sh (Kaggle devices)
  [ -f "$1/final.pt" ] || { echo "[239] $1 has no final.pt" >&2; exit 1; }
}

last_ckpt() { ls "$1"/ckpt/u*.pt | sort | tail -1; }

match() {  # tag net opp pairs seed [pool]
  if [ -n "${6:-}" ]; then MATCH_DECK_POOL=$6 CORES=$N bash organic/raw_match.sh "$1" "$2" "$3" "$4" "$5" "$BASE/eval"
  else CORES=$N bash organic/raw_match.sh "$1" "$2" "$3" "$4" "$5" "$BASE/eval"; fi
}

case "${1:-}" in
smoke)
  mv "$BASE/smoke" "$BASE/smoke.old.$(date +%s)" 2>/dev/null || true
  train "$BASE/smoke" 2 200 0.4 "$M2"
  grep -c '"games_by_env"' "$BASE/smoke/log.jsonl"
  grep -o '"games_by_env": {[^}]*}' "$BASE/smoke/log.jsonl" | tail -2
  ;;
train1)
  stage1_273
  train "$BASE/J1" ${UPDATES:-100} ${GAMES:-2000} ${HOURS:-6.5} "${INIT:-$M2}" ;;
train2)
  C=${INIT:-$(last_ckpt "$BASE/J1")}; echo "[239] J2 from $C"
  [ -f "${C%.pt}.orgw" ] || $PY organic/export_go.py "$C"
  stage1_273
  SEED=${SEED:-23905} train "$BASE/J2" ${UPDATES:-100} ${GAMES:-2000} ${HOURS:-6.5} "$C" ;;
eval)
  E=$BASE/eval; mkdir -p "$E"
  if [ ! -f "${A7X%.pt}.orgw" ]; then  # a7 made MH3-ready exactly as 228 made A-x-fbm (pad, card_x + plctr, export)
    mkdir -p "$BASE/a7-fb-pad" "$BASE/a7-x-fbm"
    env -u ORGANIC_PLCTR -u ORGANIC_SET GORGE_CARDS=${GORGE_CARDS:-wt-228d/.cards} $PY organic/pad_217.py "$A7FB" "$BASE/a7-fb-pad/final.pt" --from fdnblb --to fdnblbmh3
    env -u ORGANIC_PLCTR $PY organic/convert_227.py "$BASE/a7-fb-pad/final.pt" "$A7X" --card-x --plctr
    $PY organic/export_go.py "$A7X"
  fi
  for r in j1 j2; do
    R=$(echo $r | tr j J)
    match "${r}_mh3" "$BASE/$R/final.pt" "$M2" ${PAIRS:-2000} 23901 $MH3
    match "${r}_fdn" "$BASE/$R/final.pt" "$M2" ${PAIRS:-2000} 23902
  done
  match j2_fdn_vs_a "$BASE/J2/final.pt" "$A" ${FDN_A_PAIRS:-10000} 23903
  match j2_fdn_vs_a7 "$BASE/J2/final.pt" "$A7X" ${FDN_A7_PAIRS:-20000} 23907   # the Foundations pass mark (21 Dec)
  match a_vs_a7_mh3 "$A" "$A7X" ${PAIRS:-2000} 23906 $MH3
  $PY - "$E" <<'PYEOF'
import json, sys
from pathlib import Path
e = Path(sys.argv[1])
tags = {"j1_mh3": 23901, "j1_fdn": 23902, "j2_mh3": 23901, "j2_fdn": 23902, "j2_fdn_vs_a": 23903,
        "j2_fdn_vs_a7": 23907, "a_vs_a7_mh3": 23906}
res = {t: json.loads((e / f"{t}_s{s}.json").read_text()) for t, s in tags.items()}
res["predicted"] = {"j2_mh3 (vs M2)": "0.52-0.57", "j2_fdn (vs M2)": "0.53-0.57", "j2_fdn_vs_a": "0.48-0.51",
                    "a_vs_a7_mh3 (no MH3 training)": "0.49 (0.47-0.51)"}
f = res["j2_fdn_vs_a7"]
res["fdn_pass"] = {"rule": "95% low end of J2 vs a7 on FDN above 0.49 (21 Dec)",
                   "low95": round(f["score"] - f["ci95"], 5), "pass": bool(f["score"] - f["ci95"] > 0.49)}
print(f"[239] Foundations pass mark: {res['fdn_pass']}", flush=True)
(e / "result.json").write_text(json.dumps(res, indent=1))
for t in tags:
    print(f"[239] {t}: {res[t]['score']:.4f} +- {res[t]['ci95']:.4f} ({res[t]['pairs']} pairs)", flush=True)
PYEOF
  ;;
*) echo "usage: run_239.sh smoke|train1|train2|eval" >&2; exit 2 ;;
esac
