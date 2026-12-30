#!/bin/bash
# Exp 175: a6 continuations with higher entropy and/or a reference pull ("magnet"), and a league of past crowns.
#   organic/run_175.sh ENT MAG     ENT in {0.01, 0.05, 0.1, 0.2}; MAG 0 (off) or 1 (--ref-beta 0.02, reference moved
#                                  every 50 updates). Every arm: 30% of games against past copies (crowns a3-a6 plus
#                                  learner snapshots) picked by x(1-x), a third of those picks forced to a crown.
#   Plain arm (control): ENT 0.01 MAG 0, which still has the league; set POOL=0 for a no-league control.
# Settings follow a6's own run (lr 7.5e-5, 2,000 games per update, 256 slots). Library: the a6-era build
# (organic/liborganic-173.dylib works; no search is used). Short runs: wall and CPU caps below, plateau rule on.
cd "$(dirname "$0")/.."
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-173b.dylib}
A6=organic/runs/098-judge-credit/kaggle/J
ENT=$1; MAG=$2; ARM=e${ENT}_m${MAG}; RUN=${RUN:-organic/runs/175-entropy-league/$ARM}
POOLS=${POOL:-0.3}
EXTRA=""
[ "$MAG" = 1 ] && EXTRA="--ref-beta 0.02 --ref-every 50"
[ "$POOLS" != 0 ] && EXTRA="$EXTRA --pool-share $POOLS --pfsp --pool-floor 0.33 --pool-paths organic/runs/069-speed/a3.orgw organic/runs/074-a4/A/final.orgw organic/runs/080-a5/L/final.orgw $A6/final.orgw"
exec nice -n 5 draft-zero/.venv/bin/python organic/train_a4.py --run $RUN --init $A6/final.pt --init-go $A6/final.orgw \
  --games ${GAMES:-2000} --slots ${SLOTS:-256} --lr 7.5e-5 --vf ${VF:-1.0} --epochs 2 --ent $ENT --seed ${SEED:-21750} \
  --eval-every 5 --eval-pairs 300 --eval-seed ${EVAL_SEED:-21751} --hours ${HOURS:-4} --cpu-hours ${CPU_HOURS:-14} \
  --threads ${THREADS:-2} --go-threads ${GO_THREADS:-2} --collectors 2 $EXTRA
