#!/bin/bash
# Exp 206: a8's network (a7's weights) trained for 4 million more self-play games on a Colab L4, at most 50 compute
# units in all (set 22 Dec). organic/watch_206.py runs and guards the training; organic/cloud/colab_206.py (Mac, queue)
# opens and closes the Colab machine.
#
#   box       Mac, light: network, Foundations pool, code and the Linux engine -> $BOX/{box.tar.gz,libs}, for Colab, and
#             the same as the Kaggle dataset mtg-rl-box-206
#   rehearse  Kaggle GPU: the whole run in small, with the checks that need a GPU -> $BASE/rehearsal/result.json
#   settle    Kaggle GPU: the rehearsal's step-size check with settled optimizer averages -> $BASE/settle/settle.json
#   gate      Mac, light: fails unless the rehearsal and settle passed
#   vm        the long run (started on the Colab machine by colab_206_remote.py)
#   score     Mac CPU: the learning curve, the final against a8's network and against the 2-million version
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=organic/runs/206-long-horizon
BOX=$BASE/box
A8NET=organic/runs/170-retrain-corrected/pick/final.pt   # CROWNED_BOT.md: a8 plays a7's network unchanged
EVAL=organic/runs/080-a5/L/config.json                   # held-out decks of the raw ladders
POOL=draft-zero/data/gorge/pool.tsv
PY=${PY:-draft-zero/.venv/bin/python}
export ORGANIC_GONET=${ORGANIC_GONET:-vec}   # exp 295's forward, in the Linux library packed here; the Mac's score stage sets its own

case "${1:-}" in
box)
  # engine206.tgz: base/{libs,cards}, built for Linux in the cloud; engine206.sha256 names it and engine206.rev its commit
  ( cd "$BOX" && shasum -a 256 -c engine206.sha256 )
  T=$(mktemp -d /tmp/box206.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic"
  tar -xzf "$BOX/engine206.tgz" -C "$T"
  mv "$T/base/libs" "$T/libs"; mv "$T/base/cards" "$S/gorge-organic/.cards"
  [ -f "$T/libs/liborganic-torch.so" ] || cp "$T/libs/liborganic.so" "$T/libs/liborganic-torch.so"   # Kaggle set-up loads both
  cp organic/*.py organic/raw_match.sh organic/run_206.sh organic/kaggle_tee.sh "$S/organic/"
  cp organic/cloud/*.sh organic/cloud/colab_206_remote.py "$S/organic/cloud/"
  copy() { mkdir -p "$S/$(dirname "$1")"; cp -L "$1" "$S/$1"; }
  copy "$A8NET"; copy "${A8NET%.pt}.orgw"
  copy organic/runs/280-searched-anchors/crown_decks.tsv   # the sealed crowning decks stay out of every check here
  copy "$POOL"
  mkdir -p "$S/draft-zero/data/gorge/decks" "$S/$(dirname $EVAL)"
  awk -F'\t' 'NR > 1 {print $1 ".json"}' "$POOL" > "$T/decks.txt"
  tar -C draft-zero/data/gorge/decks -chf - -T "$T/decks.txt" | tar -C "$S/draft-zero/data/gorge/decks" -xf -
  python3 - "$EVAL" "$S" <<'PYEOF'
import json, sys
from pathlib import Path
src, stage = sys.argv[1:]
c = json.load(open(src))
decks = [Path("draft-zero/data/gorge/decks") / Path(d).name for d in c["eval_decks"]]   # same order, so the same deals
missing = [str(d) for d in decks if not (Path(stage) / d).exists()]
assert not missing, f"{len(missing)} held-out decks are not in the pool: {missing[:3]}"
(Path(stage) / src).write_text(json.dumps({"deck_pool": "draft-zero/data/gorge/pool.tsv", "eval_decks": list(map(str, decks))}))
print(len(decks), "held-out decks")
PYEOF
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=$(cat "$BOX/engine206.rev")"
    echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=a7"; } | tee "$S/BUILD_INFO"
  COPYFILE_DISABLE=1 tar -czf "$T/box.tar.gz" -C "$T" mtg-rl
  rm -rf "$S" "$BOX/libs"; cp -R "$T/libs" "$BOX/libs"; cp "$T/box.tar.gz" "$BOX/box.tar.gz"
  ls -lh "$BOX"
  [ -z "${NO_UPLOAD:-}" ] || exit 0
  export TARBALL=$T/box.tar.gz DS_SLUG=mtg-rl-box-206 DS_TITLE="mtg-rl box 206"
  bash organic/cloud/kaggle/push.sh dataset "$T/libs"
  D=$BOX DS_SLUG=$DS_SLUG bash organic/launch_kaggle_box.sh wait ;;
rehearse)
  R=$BASE/rehearsal; mkdir -p "$R"
  DEV=${DEV:-cuda}
  . organic/kaggle_tee.sh
  N=${CORES:-4}
  # 1. one update's games, then: rows padded on the GPU give the same inputs and the same step as before
  $PY organic/bench_train.py collect /tmp/b206.npz --ckpt $A8NET --go ${A8NET%.pt}.orgw --deck-pool $POOL --games ${BATCH_GAMES:-3000}
  for mb in 2048 8192; do
    run_tagged same$mb "$R/log.txt" $PY organic/verify_273.py real --batch /tmp/b206.npz --check datadev --deck-pool $POOL \
      --ckpt $A8NET --device $DEV --rows ${SAME_ROWS:-16384} --minibatch $mb
  done
  # 2. what larger steps do to one update, judged on other games
  run_tagged step "$R/log.txt" $PY organic/watch_206.py step --batch /tmp/b206.npz --init $A8NET --out "$R/step.json" --device $DEV
  # 3. the learner alone, old and new settings
  for x in "--minibatch 2048" "--minibatch 8192" "--minibatch 8192 --data-device" "--minibatch 16384 --data-device"; do
    run_tagged learner "$R/learner.txt" $PY organic/bench_train.py time /tmp/b206.npz --ckpt $A8NET --deck-pool $POOL --device $DEV \
      --epochs 1 --breakdown 0 --sdpa --chunk-backward $([ "$DEV" = cpu ] || echo "--fused-adam --nb-copies") $x "--tag=${x// /_}"
  done
  rm -f /tmp/b206.npz
  # exp 295: self-play alone, the old forward and the new one, in the order old new new old
  for f in go vec vec go; do
    ORGANIC_GONET=$f run_tagged "play-$f" "$R/play.txt" $PY organic/bench_train.py collect /tmp/p206.npz --go ${A8NET%.pt}.orgw \
      --deck-pool $POOL --games ${PLAY_GAMES:-3000}
  done
  rm -f /tmp/p206.npz
  # 4. the supervisor: speed check, a killed trainer, the gate match, a second start from its own files
  W=$R/run; G=${GAMES:-2000}
  sup() { $PY organic/watch_206.py run --out "$W" --init $A8NET --device $DEV --games "$G" --play-threads "$N" --gate-min 0.3 \
            --gate-pairs ${GATE_PAIRS:-400} --check-min 60 --target ${TARGET:-20000} "$@"; }
  ( for i in $(seq 1 720); do   # kill the trainer once, after the speed check has passed
      sleep 5
      if grep -q '"phase": "training"' "$W/state.json" 2>/dev/null; then sleep ${KILL_AFTER:-20}; pkill -9 -f "organic/train_a4.py --run" || true; break; fi
    done ) &
  run_tagged run1 "$R/log.txt" sup --goal $((14 * G)) --gate $((12 * G))
  wait
  run_tagged run2 "$R/log.txt" sup --goal $((18 * G)) --gate $((12 * G))
  # 5. a target no machine reaches must end the run by itself
  rc=0; W=$R/slow; run_tagged slow "$R/log.txt" sup --goal $((40 * G)) --gate 0 --target 90000000 --check-min 0.5 || rc=$?
  $PY - "$R" "$rc" "$G" <<'PYEOF'
import json, sys
from pathlib import Path
r, rc, g = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
load = lambda p: json.loads((r / p).read_text())
st, pr, slow = load("run/state.json"), load("run/progress.json"), load("slow/state.json")
rows = [json.loads(l) for f in sorted((r / "run").glob("seg*/log.jsonl")) for l in open(f) if l.startswith('{"update"')]
step = load("step.json")
kl = lambda k: (step[k + "_s0"]["kl"] + step[k + "_s1"]["kl"]) / 2
checks = {"reached the goal": st["phase"] == "done" and pr["games"] >= 18 * g,
          "went on after the kill": pr["seg"] >= 4,
          "played the gate match": "gate" in pr,
          "stopped when too slow": rc == 3 and slow["phase"] == "too slow",
          "larger steps move the odds about as far": 0.5 <= kl("mb8192_lr0.00015") / kl("mb2048_lr7.5e-05") <= 2.5,
          "steps change the odds little": all(x["kl"] < 0.03 for x in rows)}
play = {}
for l in open(r / "play.txt"):
    if l.startswith('{"games"'):
        play.setdefault(["go", "vec", "vec", "go"][sum(map(len, play.values()))], []).append(json.loads(l)["games_per_s"])
checks["the new forward plays faster"] = sum(play["vec"]) > 1.1 * sum(play["go"])
res = {"play_games_per_s": play, "pass": all(checks.values()), "checks": checks, "gate": pr.get("gate"), "step": step,
       "updates": [{k: x.get(k) for k in ("games", "wall_h", "wait_s", "train_s", "wait_cores", "rows", "kl", "entropy", "v_loss")} for x in rows]}
(r / "result.json").write_text(json.dumps(res, indent=1))
print("[206] rehearsal:", json.dumps({k: res[k] for k in ("pass", "checks", "gate")}), flush=True)
sys.exit(0 if res["pass"] else 1)
PYEOF
  ;;
settle)
  # the rehearsal's step-size check again, with Adam's averages settled as in a long run (report 3e: rule fixed before it ran)
  R=$BASE/settle; mkdir -p "$R"
  . organic/kaggle_tee.sh
  $PY organic/bench_train.py collect /tmp/s206.npz --ckpt $A8NET --go ${A8NET%.pt}.orgw --deck-pool $POOL --games ${BATCH_GAMES:-4000}
  run_tagged settle "$R/log.txt" $PY organic/watch_206.py settle --batch /tmp/s206.npz --init $A8NET --out "$R/settle.json" \
    --device ${DEV:-cuda} --settle ${SETTLE:-200}
  rm -f /tmp/s206.npz
  $PY -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1]))["pass"] else 1)' "$R/settle.json" ;;
gate)
  # every rehearsal check but the step size, which settle.json decides
  F=$(find "$BASE/kaggle" -name result.json -path '*rehearsal*' | xargs ls -t | head -1)
  S=$(find "$BASE/kaggle" -name settle.json | xargs ls -t | head -1)
  $PY - "$F" "$S" "$BASE/gate.json" <<'PYEOF'
import json, sys
r, s = (json.load(open(p)) for p in sys.argv[1:3])
checks = {k: v for k, v in r["checks"].items() if k != "larger steps move the odds about as far"}
assert len(checks) == 6, checks
checks["settled larger steps move the odds about as far"] = s["pass"]
ok = all(checks.values())
configs = 3 if s["verdict"]["mb16384_lr0.00021"]["pass"] else 2   # the third setting is only tried if it passed too
json.dump({"pass": ok, "checks": checks, "configs": configs, "verdict": s["verdict"], "gate": r["gate"]}, open(sys.argv[3], "w"), indent=1)
print(ok, checks, s["verdict"], "settings the speed check may try:", configs)
sys.exit(0 if ok else 1)
PYEOF
  ;;
vm)
  exec $PY organic/watch_206.py run --out $BASE/run --init $A8NET ${VM_ARGS:-} ;;
level)   # report section 3q: has the run levelled off? The 4-million network against the 3-million one, new deals
  : "${ORGANIC_LIB:?name the game library}"
  unset ORGANIC_GONET
  bash organic/raw_match.sh final-vs-3M $BASE/run/curve/g04002422.pt $BASE/run/curve/g03003822.pt 40000 22064 "$BASE/score-level"
  $PY - "$BASE/score-level/final-vs-3M_s22064.json" <<'PYEOF'
import json, math, sys
r = json.load(open(sys.argv[1]))
elo = lambda s: 400 * math.log10(s / (1 - s))
e, lo, hi = (elo(r["score"] + d * r["ci95"]) for d in (0, -1, 1))
v = ("lost strength" if hi < 0 else "undecided" if lo <= 0 and hi >= 6 else "levelled off" if lo <= 0
     else "still gaining, but slower than steady growth" if hi < 6 else "steady growth fits")
print(json.dumps({"elo": round(e, 2), "low": round(lo, 2), "high": round(hi, 2), "pairs": r["pairs"], "reading": v}))
PYEOF
  ;;
score)
  : "${ORGANIC_LIB:?name the game library}"
  unset ORGANIC_GONET   # the Mac's own default
  O=$BASE/score; mkdir -p "$O"
  last=$(ls $BASE/run/curve/g0*.pt | tail -1)   # not g*: gate*.pt, the 2-million copy, sorts last
  # finished matches are skipped: with another CORES their pieces would be cut differently and overlap the old ones
  [ -s "$O/final_s22061.json" ] || bash organic/raw_match.sh final "$last" $A8NET 20000 22061 "$O"   # the same deals as the 2-million check
  mid=$(ls $BASE/run/curve/gate*.pt | head -1)
  [ -s "$O/final-vs-mid_s22062.json" ] || [ "$(basename "$mid" .pt | tr -dc 0-9)" -ge "$(basename "$last" .pt | tr -dc 0-9)" ] || \
    bash organic/raw_match.sh final-vs-mid "$last" "$mid" 40000 22062 "$O"
  for f in $BASE/run/curve/g0*.pt; do
    n=$(basename "$f" .pt)   # every saved point: 10k, 30k, 100k, 250k, then the first save past each 500k
    { [ "$f" != "$last" ] && [ ! -s "$O/${n}_s22061.json" ]; } || continue
    bash organic/raw_match.sh "$n" "$f" $A8NET 5000 22061 "$O"
  done ;;
*) echo "usage: run_206.sh box|rehearse|settle|gate|vm|score" >&2; exit 2 ;;
esac
