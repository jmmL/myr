#!/bin/bash
# Exp 174 Phase A: a6 continuation with the training-only belief outputs (opponent colours and hand, --aux 0.05; the
# opponent's unseen cards over the pool, --aux-lib 0.05). Control: exp 173's plain arm P (same trainer, settings and
# caps; only the seed differs, and sigma_seed is below eval noise, AGENTS.md section 2.6), so no second control run.
#   organic/run_174.sh H
# Library: any a6-era build (no search); organic/liborganic-173b.dylib (same as its control, 173 arm P). --collectors 2 as 173 P.
cd "$(dirname "$0")/.."
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-173b.dylib}
A6=organic/runs/098-judge-credit/kaggle/J
RUN=${RUN:-organic/runs/174-belief-head/${1:-H}}
exec nice -n 5 draft-zero/.venv/bin/python organic/train_a4.py --run $RUN --init $A6/final.pt --init-go $A6/final.orgw \
  --games ${GAMES:-2000} --slots ${SLOTS:-256} --lr 7.5e-5 --vf ${VF:-1.0} --epochs 2 --ent 0.01 --seed ${SEED:-21740} \
  --eval-every 5 --eval-pairs 300 --eval-seed ${EVAL_SEED:-21731} --hours ${HOURS:-7.5} --cpu-hours ${CPU_HOURS:-28} \
  --threads ${THREADS:-2} --go-threads ${GO_THREADS:-2} --aux 0.05 --aux-lib 0.05 --collectors 2
