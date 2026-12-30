#!/bin/bash
# Exp 173: Gumbel root search in self-play vs a matched plain-PPO continuation, both from a6, equal CPU-hours.
#   organic/run_173.sh G   Gumbel: 25% of moves searched, k = 8 candidates (Gumbel-top-k), 4 play-outs each split by
#                          sequential halving, completed-Q targets (--gumbel)
#   organic/run_173.sh P   plain PPO, same settings otherwise
#   organic/run_173.sh GT  targeted Gumbel (added 2026-12-14 from organic/gumbel_target_sim.py): every move the model is
#                          unsure of (top p < 0.90) and 5% of the rest, 2 play-outs per candidate, 1,000 games per
#                          update. Offline, that is ~2.7x G's target gain per game for ~30% less CPU per game.
# The search arms make games 30-40x slower than P, so they save and check more often (EVAL_EVERY: G 2, GT 4, P 5
# updates); every check is 300 pairs so the plateau rule is not tripped by noise. Checks never change training.
# Settings follow a6's own run (098 arm J: lr 7.5e-5, 2,000 games per update, 256 slots, ent 0.01). Stop: CPU cap
# (equal for both arms), wall cap, or the trainer's plateau rule. Library: organic/liborganic-173b.dylib from
# gorge-organic 63e3911a15 (claude/173-collect: 173's Gumbel search + 135's PlayoutAsync + SettleShare + SetGoNet
# waiting for async searches). Both arms split their slots over 2 collector envs (--collectors 2: 1.6x faster game
# making in the 2026-12-14 smoke); G searches outside the lockstep and returns rows in batches.
cd "$(dirname "$0")/.."
export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-173b.dylib}
A6=organic/runs/098-judge-credit/kaggle/J
ARM=$1; RUN=${RUN:-organic/runs/173-gumbel-search-selfplay/$ARM}
case $ARM in G) EE=2 ;; GT) EE=4; GAMES=${GAMES:-1000} ;; *) EE=5 ;; esac
COMMON="--run $RUN --init $A6/final.pt --init-go $A6/final.orgw --games ${GAMES:-2000} --slots ${SLOTS:-256}
  --lr 7.5e-5 --vf ${VF:-1.0} --epochs 2 --ent 0.01 --seed ${SEED:-21730} --eval-every ${EVAL_EVERY:-$EE} --eval-pairs 300 --eval-seed ${EVAL_SEED:-21731}
  --hours ${HOURS:-7.5} --cpu-hours ${CPU_HOURS:-28} --threads ${THREADS:-2} --go-threads ${GO_THREADS:-2}"
case $ARM in
  G) exec nice -n 5 draft-zero/.venv/bin/python organic/train_a4.py $COMMON --playout 4 --playout-cap 8 --gumbel \
       --playout-frac 0.25 --playout-rows 16 --stop-z 0 --search-norm ${SEARCH_NORM:-searched} --value-blend ${VALUE_BLEND:-0.0} \
       --playout-async --playout-workers 2 --settle-share 0.5 --collectors 2 ;;
  GT) exec nice -n 5 draft-zero/.venv/bin/python organic/train_a4.py $COMMON --playout 2 --playout-cap 8 --gumbel \
       --playout-max-p 0.90 --playout-frac 1.0 --playout-frac-hi 0.05 --playout-rows 16 --stop-z 0 --search-norm ${SEARCH_NORM:-searched} --value-blend ${VALUE_BLEND:-0.0} \
       --playout-async --playout-workers 2 --settle-share 0.5 --collectors 2 ;;
  P) exec nice -n 5 draft-zero/.venv/bin/python organic/train_a4.py $COMMON --collectors 2 ;;
  *) echo "usage: $0 G|GT|P"; exit 2 ;;
esac
