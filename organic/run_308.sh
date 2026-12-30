#!/bin/bash
# Exp 308: the joint MH3 + Foundations training on Kaggle's free GPU, on every best-of-one draft deck (report, section 2c). organic/setup_308.json
# names the start, the engine, the deck lists and the package: change them there. The run on the old decks, never launched, is this file at 25bb63cd.
#   start    the start in setup_308.json, with a row for every card of the engine -> $BASE/starts/A.pt, A.orgw, A.json (move entropy); K2 and a9 likewise
#   box      a Linux machine: start, the deck lists (checked with this very engine), the old MH3 held-out decks, code, engine -> dataset "box"
#   train A  Kaggle GPU. Goes on from A's furthest save under $IN (KERNEL_SOURCES), else from the start. TO=n: stop at n updates in all.
#            PLAN=3: the mounted plan of "half" says how many updates that save must have, and whether 16 rounds a call may be used
#   land U.. Mac, light: saves from the sessions that came back -> $BASE/nets/A<U>.pt
#   half     Mac: the first session against the start -> plan 3, or no second session (GO_ON=1: whatever the scores, when set by hand)
#   eval     Mac: the final network, by the report's pass marks, and the average of the last five saves beside it
# half and eval also play the new held-out decks, for information: the marks are read from the old ones.
# COMPILE=1: the compiled step (exp 300). PICK_ROWS=0.5 (PICK_CAP=20): exp 307, not proven, off.
# SMOKE=1 train A: the two-update test before the first long session (smoke_gpu.py), with that session's own settings -> $BASE/smoke/smoke.json
# STEP_ROUNDS=16 (exp 331): self-play plays 16 rounds a call. The same games, checked on the machine first (same_games).
# If the check or the trainer fails, the session goes on with one round a call, and keeps COMPILE. If the trainer dies again with
# COMPILE=1, it goes on from its furthest save with the ordinary step (NO_FALLBACK=1: it fails instead).
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=${BASE:-organic/runs/308-bo1}
SETUP=${SETUP:-organic/setup_308.json}
K2=organic/runs/301-mh3-joint-more/K2/final.pt       # the MH3 bot's network
A9X=organic/runs/308-mh3-next/206x.pt                # a9's and a10's network in the MH3 format, made by the first 308-box
OLD_MH3=draft-zero/data/gorge-mh3/pool.tsv           # its held-out decks: the yardstick, and the small checks during training
MH3=draft-zero/data/bo1-mh3/pool.tsv                 # drawn from the lists by "draw" at the start of every session
FDN=draft-zero/data/bo1-fdn/pool.tsv
PY=${PY:-draft-zero/.venv/bin/python}
IN=${IN:-/kaggle/input}
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1

setup() { $PY -c 'import json, sys; v = json.load(open(sys.argv[1]))[sys.argv[2]]; print(" ".join(v) if isinstance(v, list) else v if isinstance(v, str) else json.dumps(v))' "$SETUP" "$1"; }
ENGINE=${ENGINE:-$(setup engine)}
LISTS=$(setup lists)
export WANT_LIB=${WANT_LIB-$(setup engine_lib)}   # the guard stops a session that plays with another library

export_pt() {
  $PY - "$1" <<'PYEOF'
import sys
from pathlib import Path
sys.path.insert(0, "organic")
from env import Env
from export_go import export
from model import load
import card_rows
env = card_rows.probe()
print("[308] exported", export(load(sys.argv[1], env.spec, env.cards()).eval(), Path(sys.argv[1]).with_suffix(".orgw")))
PYEOF
}

draw() {  # every training deck of the lists (DECKS=n: n a set, others in every session), and the old MH3 held-out decks for the small checks
  $PY organic/draw_decks.py "$LISTS/mh3.tsv.gz" train "${DECKS:-0}" "$1" "$(dirname $MH3)" $OLD_MH3
  $PY organic/draw_decks.py "$LISTS/fdn.tsv.gz" train "${DECKS:-0}" "$1" "$(dirname $FDN)"
}

same_rows() {  # self-play of a few rounds with the 512-bit network off and on, with the run's switches: 0 if every row is the same
  local k h=()
  for k in 0 1; do
    h+=("$(ORGANIC_AVX512=$k $PY organic/bench_302.py "$BASE/starts/A.orgw" $MH3 $FDN --rounds "${ROUNDS:-100}" --extra "$(setup match_extra)" | sed -n 's/.*"hash": "\([0-9a-f]*\)".*/\1/p')")
  done
  echo "[308] rows with the 512-bit network off and on: ${h[*]}"
  [ -n "${h[0]}" ] && [ "${h[0]}" = "${h[1]}" ]
}

less_hours() { HOURS=$(awk -v h="${HOURS:?}" -v s=$((SECONDS - $1)) 'BEGIN {h -= s / 3600; print (h > 0.01 ? h : 0.01)}'); }   # since second $1

same_games() {  # exp 331: self-play of a few rounds with 1 and with STEP_ROUNDS rounds a call: 0 if every row is the same. A crash or a hang: not 0
  local k h=() o; o=$(mktemp -d /tmp/same331.XXXXXX)
  for k in 1 "$STEP_ROUNDS"; do
    h+=("$(CORES=${CORES:-4} timeout -k 10 "${SAME_S:-150}" $PY organic/bench_331.py "$BASE/starts/A.orgw" "$o/$k.json" $MH3 $FDN --warm $((2 * STEP_ROUNDS)) --rounds $((20 * STEP_ROUNDS)) --step-rounds "$k" --extra "$(setup match_extra)" \
      | tee /dev/stderr | sed -n 's/.*"rows_hashed": \([1-9][0-9]*\), "hash": "\([0-9a-f]*\)".*/\1 \2/p' || true)")
  done
  rm -rf "$o"
  echo "[308] finished rows with 1 and $STEP_ROUNDS rounds a call: ${h[0]} | ${h[1]}"
  [ -n "${h[0]}" ] && [ "${h[0]}" = "${h[1]}" ]
}

train() {  # ARM
  local arm=$1 n=0 c="" left
  local f; f=$($PY organic/rules_308.py furthest "$IN" "$arm")   # an error here ends the session: never start over by mistake
  if [ -d "$BASE/crashed" ]; then local f2; f2=$($PY organic/rules_308.py furthest "$BASE/crashed" "$arm"); f=$(printf '%s\n%s\n' "$f" "$f2" | sort -n | tail -1); fi
  read -r n c <<< "$f" || true
  n=${n:-0}; c=${c:-$BASE/starts/$arm.pt}
  # the plan says how far it has come; less means that an earlier session isn't mounted (Kaggle only warns)
  [ "$n" -ge "${NEED:-0}" ] || { echo "[308] $arm has $n updates here, the plan expects $NEED: an earlier session is not mounted" >&2; exit 4; }
  left=$(( ${TO:-1000000} - n ))
  [ "$left" -gt 0 ] || { echo "[308] $arm already has $n updates"; return 0; }
  local seed=$((308000 + n)) d0=$SECONDS   # new deals in every session
  local t216="" pp=${PYTHONPATH:-}      # PyTorch 2.16 on Kaggle, for the checks below and the trainer; its minutes come off HOURS
  [ ! -f organic/torch216.py ] || t216=$($PY organic/torch216.py || true)
  [ -z "$t216" ] || export PYTHONPATH=$t216${pp:+:$pp}
  draw $seed
  export ORGANIC_GONET=vec ORGANIC_LEANROW=1 ORGANIC_AVX512=0
  if [ -n "${AVX512:-}" ]; then export ORGANIC_AVX512=$AVX512   # the compile test's later runs: already checked on this machine
  elif grep -q avx512f /proc/cpuinfo && same_rows; then export ORGANIC_AVX512=1; fi
  # a try after a crash gets its own folder: run_kaggle.py's copies only add files, so in the same folder the crashed try's later
  # saves would stay beside the new resume.json and count too high in the next session
  local x=(); read -ra x <<< "$(setup train_flags)"   # --all-options --keep-hand, as in 334
  local R=$BASE${AGAIN:+/after-$AGAIN}/$arm; rm -rf "$R"; mkdir -p "$R" "$BASE/init"
  less_hours $d0   # so do the draw and the check above
  [ -z "${PICK_ROWS:-}" ] || x+=(--pick-rows "$PICK_ROWS" --pick-cap "${PICK_CAP:-20}")
  [ -z "${COMPILE:-}" ] || x+=(--compile)
  if [ -n "${STEP_ROUNDS:-}" ]; then
    local s0=$SECONDS
    same_games || { echo "[308] STEP_ROUNDS=$STEP_ROUNDS is not the same here: one round a call"; STEP_ROUNDS=; }
    less_hours $s0   # the check's minute or two comes out of the training hours: the session has no slack for it
  fi
  [ -z "${STEP_ROUNDS:-}" ] || x+=(--rounds "$STEP_ROUNDS")
  cp "$c" "$BASE/init/init.pt"; export_pt "$BASE/init/init.pt"
  echo "{\"arm\": \"$arm\", \"before\": $n, \"from\": \"$c\", \"seed\": $seed, \"extra\": \"${x[*]:-}\"}" | tee "$R/resume.json"
  local ev=cuda; [ "$($PY -c 'import torch; print(torch.cuda.device_count())')" -ge 2 ] && ev=cuda:1
  # 301's recipe, larger steps
  local t=(--run "$R" --init "$BASE/init/init.pt" --init-go "$BASE/init/init.orgw" \
    --deck-pool $MH3 --deck-pool2 $FDN --share2 0.5 --games "${GAMES:-2000}" --slots "${SLOTS:-256}" --collectors 1 --collectors2 1 \
    --vf 1.0 --lam 0.95 --epochs 2 --ent 0.01 --minibatch "${MB:-8192}" --lr 1.5e-4 --len-chunks 8 --train-device "${TRAIN_DEVICE:-cuda}" --eval-device "${EVAL_DEVICE:-$ev}" \
    --data-device --chunk-backward --lean-rows --fused-adam --nb-copies --sdpa --eval-every "${EVERY:-5}" --ckpt-tail 1 --eval-pairs "${EVAL_PAIRS:-100}" --eval-seed 30890 \
    --plateau 100000 --updates "$left" --hours "${HOURS:?}" --cpu-hours 60 --seed $seed ${x[@]+"${x[@]}"})
  if [ -n "${SMOKE:-}" ]; then   # the two-update test (smoke_gpu.py) of this very command, instead of the training
    CORES=${CORES:-4} $PY organic/smoke_gpu.py run "$BASE/smoke" ${COMPILE:+--grad now} -- "${t[@]}"; exit
  fi
  START_JSON="$BASE/starts/A.json" $PY organic/rules_308.py guard "$R" & local w=$! rc=0 t0=$SECONDS
  sleep 2; kill -0 $w || { echo "[308] the guard did not start" >&2; exit 1; }
  CORES=${CORES:-4} $PY organic/train_a4.py "${t[@]}" || rc=$?
  kill $w 2>/dev/null || true; wait $w 2>/dev/null || true
  [ ! -f "$R/STOPPED" ] || { echo "[308] STOPPED: $(cat "$R/STOPPED")"; exit 3; }
  if [ -n "${STEP_ROUNDS:-}${COMPILE:-}" ] && [ -z "${NO_FALLBACK:-}" ] && ! { [ "$rc" = 0 ] && [ -f "$R/final.pt" ]; }; then
    if [ -n "${STEP_ROUNDS:-}" ]; then echo "[308] the trainer failed ($rc) with STEP_ROUNDS=$STEP_ROUNDS: going on with one round a call"; STEP_ROUNDS=; c=rounds
    else echo "[308] the trainer failed ($rc) with the compiled step: going on with the ordinary one"; COMPILE=; c=compile; fi
    [ -z "$t216" ] || export TORCH216=0 PYTHONPATH="$pp"      # and on the image's torch
    mkdir -p "$BASE/crashed/$c"; mv "$R" "$BASE/crashed/$c/$arm"; AGAIN=$c
    less_hours $t0
    train "$arm"; return
  fi
  [ "$rc" = 0 ] && [ -f "$R/final.pt" ] || { echo "[308] the trainer failed ($rc)" >&2; exit 1; }
  n=$((n + $(grep -c '^{"update"' "$R/log.jsonl")))
  echo "[308] $arm: $n updates since its start"
  [ -z "${TO:-}" ] || [ "$n" -ge "$TO" ] || { echo "[308] short of $TO: run it again with this kernel mounted" >&2; exit 1; }
}

match() {  # tag net opp pairs seed out switches [pool]; switches: match_extra (both sides learned them) or match_extra_a9 (only the new network did)
  if [ -n "${8:-${FDN_EVAL:-}}" ]; then export MATCH_DECK_POOL=${8:-$FDN_EVAL}; else unset MATCH_DECK_POOL; fi   # none: Foundations held-out decks (FDN_EVAL: rehearsals)
  MATCH_EXTRA=$(setup "$7") CORES=${CORES:-8} bash organic/raw_match.sh "$1" "$2" "$3" "$4" "$5" "$6"
}

held() {  # SET: the new held-out decks -> its pool
  $PY organic/draw_decks.py "$LISTS/$1.tsv.gz" held 0 0 "$BASE/held-$1" >&2; echo "$BASE/held-$1/pool.tsv"
}

mac_engine() {
  export ORGANIC_LIB=${ORGANIC_LIB:?a library for this machine, from the source of the engine in setup_308.json} ORGANIC_GONET=${ORGANIC_GONET:-vecblas} VECLIB_MAXIMUM_THREADS=1
  local x; for x in all_options opp_all_options keep_hand; do   # an older library would ignore them without a word
    LC_ALL=C grep -aq "$x" "$ORGANIC_LIB" || { echo "[308] $ORGANIC_LIB does not know $x" >&2; exit 1; }
  done
}

of_plan() { $PY -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1" "$2"; }

upload_plan() {  # DIR N: DIR/plan.json -> private dataset mtg-rl-308n-planN, which the next session mounts. Never a second version:
  # a session could still get the first. PLAN_SFX=b makes planNb; then change EXTRA_DATASETS in the next job
  [ -z "${NO_UPLOAD:-}" ] || return 0
  local T user K=${KAGGLE:-$HOME/.local/bin/kaggle}
  eval "$(sed -n '/^resolve_user()/,/^}/p' organic/launch_kaggle_box.sh)"
  user=$(resolve_user); T=$(mktemp -d /tmp/plan308.XXXXXX)
  local ds=mtg-rl-308n-plan$2${PLAN_SFX:-}
  cp "$1/plan.json" "$T/"
  echo "{\"title\": \"$ds\", \"id\": \"$user/$ds\", \"licenses\": [{\"name\": \"other\"}]}" > "$T/dataset-metadata.json"
  if "$K" datasets status "$user/$ds" > /dev/null 2>&1; then echo "[308] $ds exists already: use PLAN_SFX" >&2; return 1; fi
  "$K" datasets create -p "$T"; rm -rf "$T"
  D=$BASE DS_SLUG=$ds bash organic/launch_kaggle_box.sh wait
}

case "${1:-}" in
start)
  mac_engine; rm -rf "$BASE/starts"; mkdir -p "$BASE/starts"
  $PY organic/rules_308.py start "$SETUP" "$BASE/starts"
  mv "$BASE/starts/A.pt" "$BASE/starts/src.pt"; $PY organic/card_rows.py widen "$BASE/starts/src.pt" "$BASE/starts/A.pt"; rm "$BASE/starts/src.pt"
  $PY -c 'import sys, torch
c = torch.load(sys.argv[1], map_location="cpu", weights_only=False); o = c["extra"]["opt"]["state"]
assert len(o) == len(c["state"]), "no optimizer state for this network"
print("[308] optimizer steps", int(o[0]["step"]))' "$BASE/starts/A.pt"
  # exp 347: a vector of its own for each effect that shared an id. After the check above: the new vectors have no optimizer state yet
  mv "$BASE/starts/A.pt" "$BASE/starts/src.pt"; $PY organic/convert_347.py "$BASE/starts/src.pt" "$BASE/starts/A.pt" --deck "$(find "$(dirname $OLD_MH3)/decks/" -name "*.json" | sort | sed -n 1p)"; rm "$BASE/starts/src.pt"
  export_pt "$BASE/starts/A.pt" ;;
box)
  [ "$(uname)" = Linux ] || { echo "[308] box runs the engine it packs: only on Linux" >&2; exit 1; }
  DS_SLUG=$(setup box); export DS_SLUG DS_TITLE="mtg-rl box ${DS_SLUG#mtg-rl-box-}"
  if [ -z "${NO_UPLOAD:-}" ]; then   # never over a box that a session may have mounted
    eval "$(sed -n '/^resolve_user()/,/^}/p' organic/launch_kaggle_box.sh)"
    ! "${KAGGLE:-$HOME/.local/bin/kaggle}" datasets status "$(resolve_user)/$DS_SLUG" > /dev/null 2>&1 || { echo "[308] $DS_SLUG exists already: name another box in $SETUP" >&2; exit 1; }
  fi
  echo "$(setup engine_sha256)  $ENGINE" | shasum -a 256 -c -
  T=$(mktemp -d /tmp/box308.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic"
  tar -xzf "$ENGINE" -C "$T"
  mv "$T/base/libs" "$T/libs"; mv "$T/base/cards" "$S/gorge-organic/.cards"
  [ -f "$T/libs/liborganic-torch.so" ] || cp "$T/libs/liborganic.so" "$T/libs/liborganic-torch.so"
  case "$(shasum -a 256 "$T/libs/liborganic.so")" in "$(setup engine_lib)"*) ;; *) echo "[308] the engine's library is not $(setup engine_lib)" >&2; exit 1 ;; esac
  # from here on this machine plays with the engine in the box, not with one of its own
  export ORGANIC_LIB=$T/libs/liborganic.so GORGE_CARDS=$S/gorge-organic/.cards LD_LIBRARY_PATH=$T/libs ORGANIC_GONET=vec
  $PY organic/deck_lists.py check --lists "$LISTS"     # every card is in or on the allowed list, and no held-out draft or deck is in training
  $PY organic/card_rows.py report                      # stops if an old card's rules changed: networks wouldn't see it
  bash organic/run_308.sh start
  cp organic/*.py organic/raw_match.sh organic/run_308.sh organic/kaggle_tee.sh "$SETUP" "$S/organic/"; cp organic/cloud/*.sh "$S/organic/cloud/"; cp organic/cloud/check_332.py organic/cloud/check_compile_300.py "$S/organic/cloud/"   # for SMOKE=1
  copy() { mkdir -p "$S/$(dirname "$1")"; cp -L "$1" "$S/$1"; }
  for x in pt orgw json; do copy "$BASE/starts/A.$x"; done
  for x in organic/card_rows/*.npz "$LISTS"/{mh3,fdn}.{tsv.gz,report.json}; do copy "$x"; done
  copy organic/runs/280-searched-anchors/crown_decks.tsv
  p=$(dirname $OLD_MH3); mkdir -p "$S/$p/decks"
  awk -F'\t' 'NR == 1 || $2 == "eval"' $OLD_MH3 > "$S/$OLD_MH3"
  awk -F'\t' 'NR > 1 {print $1 ".json"}' "$S/$OLD_MH3" > "$T/decks.txt"
  tar -C "$p/decks" -chf - -T "$T/decks.txt" | tar -C "$S/$p/decks" -xf -
  echo "old MH3 held-out decks: $(wc -l < "$T/decks.txt" | tr -d ' ')"
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "engine=$(setup engine_sha256)"; echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=308"; } | tee "$S/BUILD_INFO"   # model: one word, run_kaggle.py's set-up makes file names of it
  COPYFILE_DISABLE=1 tar -czf "$T/box.tar.gz" -C "$T" mtg-rl; ls -lh "$T/box.tar.gz"
  [ -z "${NO_UPLOAD:-}" ] || { rm -rf "$BASE/libs"; mv "$T/box.tar.gz" "$T/libs" "$BASE/"; exit 0; }
  TARBALL=$T/box.tar.gz bash organic/cloud/kaggle/push.sh dataset "$T/libs"
  D=$BASE bash organic/launch_kaggle_box.sh wait ;;
train)
  [ "${2:-}" = A ] || { echo "train A" >&2; exit 2; }
  if [ -n "${PLAN:-}" ]; then
    p=$(find "$IN" -name plan.json -path "*plan$PLAN*" | head -1); [ -n "$p" ] || { echo "[308] plan $PLAN is not mounted" >&2; exit 1; }
    cat "$p"; echo
    [ "$(of_plan "$p" pass)" = True ] || { echo "[308] the plan says: no more training"; exit 0; }
    NEED=$(of_plan "$p" need)
    [ "$(of_plan "$p" rounds_ok)" = True ] || { echo "[308] 16 rounds a call failed in the first session: one round a call"; STEP_ROUNDS=; }
  fi
  train A ;;
land) shift; $PY organic/rules_308.py points "$BASE" A "$@" ;;
half)
  for f in "$K2" "$A9X"; do [ -f "$f" ] || { echo "[308] $f is missing: the last matches need it" >&2; exit 1; }; done
  mac_engine; O=$BASE/half; N=${PAIRS:-20000}
  if [ -z "${GO_ON:-}" ]; then   # GO_ON judges the scores that are there
    bash organic/run_308.sh land last:0; for x in pt json; do mv "$BASE/nets/Alast.$x" "$BASE/nets/half.$x"; done
    [ -f "$BASE/starts/A.pt" ] || bash organic/run_308.sh start      # the box was made on another machine
    grep -q "$(setup start_sha256)" "$BASE/starts/A.json" || { echo "[308] $BASE holds another start than $SETUP names: move the folder away" >&2; exit 1; }
    match mh3 "$BASE/nets/half.pt" "$BASE/starts/A.pt" "$N" 30827 "$O" match_extra $OLD_MH3; match fdn "$BASE/nets/half.pt" "$BASE/starts/A.pt" "$N" 30828 "$O" match_extra
    for x in mh3 fdn; do match info_new_$x "$BASE/nets/half.pt" "$BASE/starts/A.pt" $((N / 2)) 30833 "$O" match_extra "$(held $x)"; done
  fi
  $PY organic/rules_308.py half "$O" "$BASE"; upload_plan "$O" 3 ;;
eval)
  mac_engine; O=$BASE/eval; mkdir -p "$O"; N=${PAIRS:-20000}
  if [ -n "${FINAL_FROM_HALF:-}" ]; then cp "$BASE/nets/half.pt" "$BASE/nets/final.pt"   # no hours were left for the second session
  else bash organic/run_308.sh land "last:$(of_plan "$BASE/half/plan.json" need)"; for x in pt json; do mv "$BASE/nets/Alast.$x" "$BASE/nets/final.$x"; done; fi
  match mh3 "$BASE/nets/final.pt" "$BASE/starts/A.pt" "$N" 30829 "$O" match_extra $OLD_MH3; match fdn "$BASE/nets/final.pt" "$BASE/starts/A.pt" "$N" 30830 "$O" match_extra
  for x in mh3 fdn; do match info_new_$x "$BASE/nets/final.pt" "$BASE/starts/A.pt" $((N / 2)) 30834 "$O" match_extra "$(held $x)"; done
  $PY organic/card_rows.py widen $K2 "$O/k2.pt"; $PY organic/card_rows.py widen $A9X "$O/a9.pt"      # rows for the engine's new cards
  match info_mh3_vs_k2 "$BASE/nets/final.pt" "$O/k2.pt" $((N / 2)) 30831 "$O" match_extra_a9 $OLD_MH3; match info_fdn_vs_a9 "$BASE/nets/final.pt" "$O/a9.pt" $((N / 2)) 30832 "$O" match_extra_a9
  # the average of the last five saves, on the same deals: what goes on to a searched match, unless the last save does better here
  if $PY organic/rules_308.py average "$BASE" A "$BASE/nets/avg.pt"; then
    match info_avg_mh3 "$BASE/nets/avg.pt" "$BASE/starts/A.pt" "$N" 30829 "$O" match_extra $OLD_MH3; match info_avg_fdn "$BASE/nets/avg.pt" "$BASE/starts/A.pt" "$N" 30830 "$O" match_extra
  fi
  $PY organic/rules_308.py final "$O" ;;
*) echo "usage: run_308.sh start|box|train A|land U..|half|eval" >&2; exit 2 ;;
esac
