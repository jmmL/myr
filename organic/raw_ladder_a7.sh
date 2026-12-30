#!/bin/bash
# Exp 199 (AGENTS.md: raw ladder at every crowning): a7 (170 arm NJ, crowned 2026-12-16) plays every earlier a-line
# crown raw (sampled policy, no search), 2,000 held-out pairs each, seed 21625, as 162 did for a6. a7 was trained on
# the corrected game, so this runs on the corrected build (lib 173b); 162's rows used lib 162 (before the corrections).
# Run by the queue only. 4 matchups at a time, CORES split between them.
cd "$(dirname "$0")/.."
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-173b.dylib}
OUT=organic/runs/199-raw-ladder-a7; mkdir -p $OUT
T=$(CORES=${CORES:-8} python3 organic/cores.py --share 4)
m() { case $1 in a3) echo organic/runs/055-wide/final.pt ;; a4) echo organic/runs/074-a4/A/final.pt ;;
       a5) echo organic/runs/080-a5/L/final.pt ;; a6) echo organic/runs/098-judge-credit/kaggle/J/final.pt ;;
       a7) echo organic/runs/170-retrain-corrected/pick/final.pt ;; esac; }
run() { CORES=$T nice -n 5 draft-zero/.venv/bin/python organic/h2h.py organic/runs/080-a5/L $(m $1) $(m $2) \
          --pairs 2000 --seed 21625 --threads $T > $OUT/$1-vs-$2.json; echo "[199] $(date -u +%T) $1 vs $2 done"; }
run a7 a3 & run a7 a4 & run a7 a5 & run a7 a6 & wait
cat $OUT/*.json
