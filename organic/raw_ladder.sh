#!/bin/bash
# Exp 162 (amended 2026-12-14: raw anchors, no search): every pair of a3, a4, a5, a6 plays raw (sampled
# policy, no search) on 2,000 held-out pairs, seed 21625. Cumulative gains show as a monotonic ladder; rock-paper-
# scissors shows as a cycle. 3 matchups at a time, 2 torch threads each (~12 min per matchup).
cd "$(dirname "$0")/.."
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-162.dylib}
OUT=organic/runs/162-anchor-ladder/raw; mkdir -p $OUT
m() { case $1 in a3) echo organic/runs/055-wide/final.pt ;; a4) echo organic/runs/074-a4/A/final.pt ;;
       a5) echo organic/runs/080-a5/L/final.pt ;; a6) echo organic/runs/098-judge-credit/kaggle/J/final.pt ;; esac; }
run() { nice -n 5 draft-zero/.venv/bin/python organic/h2h.py organic/runs/080-a5/L $(m $1) $(m $2) \
          --pairs 2000 --seed 21625 --threads 2 > $OUT/$1-vs-$2.json; }
run a6 a3 & run a6 a4 & run a6 a5 & wait
run a5 a3 & run a5 a4 & run a4 a3 & wait
cat $OUT/*.json
