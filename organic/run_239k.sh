#!/bin/bash
# Exp 239 on Kaggle: the joint MH3 + Foundations training on one T4 with all 4 CPU cores, instead of the Mac (21
# Dec: allowed for 239 if a two-update test projects 10 hours or less for the 200 updates; else 239 stays on the Mac).
# The recipe is run_239.sh's own train1/train2; only devices and the learner's length chunks are set here.
# Engine: gorge claude/239-fresh 29cf4b0607, the Mac's liborganic-239 commit, built for Linux with OpenBLAS.
#
#   box      Mac, light: package M2, both training pools, the code and the Linux engine as mtg-rl-box-239
#   test     Kaggle GPU: 2 updates of the full recipe (2,000 games each) -> $BASE/ktest/test.json with the projection
#   train1   Kaggle GPU: M2 -> J1, 100 updates       train2   Kaggle GPU: J1's last checkpoint -> J2, 100 updates
#            Both fail unless all 100 updates are done. A cut-off run goes on from its last checkpoint (every 5
#            updates, optimizer state included) when a new session mounts its output (KERNEL_SOURCES).
#   gate     Mac, light: passes only if the test's projection is <= 10 hours
#   land J1|J2   Mac, light: put a downloaded arm where run_239.sh train2/eval look for it
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
BASE=organic/runs/239-mh3-joint
M2=organic/runs/234-mh3-adaptation/M2
REV=29cf4b0607fdd666fb7d8f360b1da3387ba937e3
PY=${PY:-draft-zero/.venv/bin/python}
IN=${IN:-/kaggle/input}
UPDATES=${UPDATES:-100}
MAX_H=10

kaggle_env() {
  export ORGANIC_GONET=go   # as on the Mac; on Linux this is the Go forward with OpenBLAS
  export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1   # as in run_239.sh; the checkpoint export below needs them too
  local ev=cuda; [ "$($PY -c 'import torch; print(torch.cuda.device_count())')" -ge 2 ] && ev=cuda:1
  export LEN_CHUNKS=${LEN_CHUNKS:-8} NO_244=1 NO_273=1 CPU_HOURS=${CPU_HOURS:-40}
  export TRAIN_EXTRA="--train-device ${TRAIN_DEVICE:-cuda} --eval-device ${EVAL_DEVICE:-$ev} --fused-adam --nb-copies --sdpa"
}

furthest() {  # arm -> "updates-done checkpoint" of its furthest checkpoint in the mounted kernel outputs (or nothing)
  $PY - "$1" "$IN" <<'PYEOF'
import json, sys
from pathlib import Path
arm, root = sys.argv[1:]
best = None
for c in Path(root).rglob(f"{arm}/ckpt/u*.pt"):
    r = c.parent.parent / "resume.json"   # a continued arm: checkpoints count from its own session's start
    n = int(c.stem[1:]) + 1 + (json.loads(r.read_text())["before"] if r.exists() else 0)
    if "ktest" not in c.parts and (best is None or n > best[0]):
        best = (n, c)
if best:
    print(*best)
PYEOF
}

export_pt() {  # x.pt -> x.orgw on a training deck (organic/export_go.py's parity file needs held-out decks, not packed)
  $PY - "$1" <<'PYEOF'
import sys
from pathlib import Path
sys.path.insert(0, "organic")
from env import Env
from export_go import export
from model import load
pool = Path("draft-zero/data/gorge/pool.tsv")
deck = pool.parent / "decks" / (pool.read_text().splitlines()[1].split("\t")[0] + ".json")
env = Env([deck, deck], batch=1)
print("[239k] exported", export(load(sys.argv[1], env.spec, env.cards()).eval(), Path(sys.argv[1]).with_suffix(".orgw")))
PYEOF
}

arm() {  # J1|J2 stage seed
  local a=$1 stage=$2 seed=$3 c="" n=0
  kaggle_env
  read -r n c <<< "$(furthest "$a")" || true
  n=${n:-0}
  if [ "$n" -gt 0 ]; then
    seed=$((seed + 1000 + n))   # new deals, not a replay of the first session's
  elif [ "$a" = J2 ]; then
    local m; read -r m c <<< "$(furthest J1)" || true
    [ "${m:-0}" -ge "$UPDATES" ] || { echo "[239k] J1 has ${m:-0} of $UPDATES updates under $IN" >&2; exit 1; }
  fi
  if [ "$n" -lt "$UPDATES" ]; then
    if [ -n "$c" ]; then
      mkdir -p "$BASE/init-$a"; cp "$c" "$BASE/init-$a/init.pt"; export INIT=$BASE/init-$a/init.pt
      export_pt "$INIT"
    fi
    mkdir -p "$BASE/$a"
    echo "{\"before\": $n, \"from\": \"${c:-$M2/final.pt}\", \"seed\": $seed}" | tee "$BASE/$a/resume.json"
    SEED=$seed UPDATES=$((UPDATES - n)) bash organic/run_239.sh "$stage"
  fi
  # the trainer also writes final.pt when it stops on time, so count the updates
  local got
  got=$(( n + $(grep -c '^{"update"' "$BASE/$a/log.jsonl") ))
  echo "[239k] $a: $got of $UPDATES updates"
  [ "$got" -ge "$UPDATES" ] || { echo "[239k] $a is short: run it again with this kernel's output mounted" >&2; exit 1; }
}

case "${1:-}" in
box)
  K=${KDIR:-$BASE/kaggle-box}   # base239.tgz (liborganic.so + OpenBLAS + compiled cards) from the cloud build
  ( cd "$K" && shasum -a 256 -c base239.sha256 )
  T=$(mktemp -d /tmp/box239.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic" "$T/libs"
  tar -xzf "$K/base239.tgz" -C "$T"            # -> $T/base/{libs,cards}
  mv "$T"/base/libs/* "$T/libs/"; mv "$T/base/cards" "$S/gorge-organic/.cards"
  # the runner loads a second library too (the torch-forward build); 239 never uses it, so it is the same file
  cp "$T/libs/liborganic.so" "$T/libs/liborganic-torch.so"
  if [ -d wt-239/.cards/kernel-tables ]; then  # same card tables as the Mac's build of this commit
    k=$(ls "$S/gorge-organic/.cards/kernel-tables")
    [ -d "wt-239/.cards/kernel-tables/$k" ] || { echo "the Mac's build has no card tables $k" >&2; exit 1; }
  fi
  cp organic/*.py organic/run_239.sh organic/run_239k.sh organic/kaggle_tee.sh "$S/organic/"
  cp organic/cloud/*.sh "$S/organic/cloud/"
  copy() { mkdir -p "$S/$(dirname "$1")"; cp -L "$1" "$S/$1"; }
  copy $M2/final.pt; copy $M2/final.orgw
  copy organic/runs/280-searched-anchors/crown_decks.tsv   # so the in-training checks leave the sealed decks out
  pool() {  # name splits-regex: the pool's rows and decks of those splits
    local p=draft-zero/data/$1
    mkdir -p "$S/$p/decks"
    awk -F'\t' -v re="^($2)\$" 'NR == 1 || $2 ~ re' "$p/pool.tsv" > "$S/$p/pool.tsv"
    awk -F'\t' 'NR > 1 {print $1 ".json"}' "$S/$p/pool.tsv" > "$T/decks.txt"
    tar -C "$p/decks" -chf - -T "$T/decks.txt" | tar -C "$S/$p/decks" -xf -
    echo "$1: $(wc -l < "$T/decks.txt" | tr -d ' ') decks"
  }
  pool gorge-mh3 'train|eval'   # eval: the checks during training, as on the Mac
  pool gorge train
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=$REV"
    echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=m2"; } | tee "$S/BUILD_INFO"
  COPYFILE_DISABLE=1 tar -czf "$T/box.tar.gz" -C "$T" mtg-rl
  rm -rf "$S"; ls -lh "$T/box.tar.gz"
  [ -z "${BOX_ONLY:-}" ] || { mkdir -p "$BOX_ONLY"; cp "$T/box.tar.gz" "$T"/libs/* "$BOX_ONLY/"; exit 0; }
  export TARBALL=$T/box.tar.gz DS_SLUG=mtg-rl-box-239 DS_TITLE="mtg-rl box 239"
  bash organic/cloud/kaggle/push.sh dataset "$T/libs"
  D=$BASE/kaggle-box DS_SLUG=$DS_SLUG bash organic/launch_kaggle_box.sh wait ;;
test)
  . organic/kaggle_tee.sh
  mkdir -p "$BASE/ktest"
  kaggle_env
  BASE=$BASE/ktest UPDATES=2 HOURS=1.0 GAMES=${GAMES:-2000} SEED=23990 run_tagged test "$BASE/ktest/stdout.log" bash organic/run_239.sh train1
  $PY - "$BASE/ktest" $MAX_H <<'PYEOF'
import json, sys
from pathlib import Path
d, cap = Path(sys.argv[1]), float(sys.argv[2])
rows = [json.loads(l) for l in open(d / "J1/log.jsonl") if l.startswith('{"update"')]
assert len(rows) == 2, f"{len(rows)} updates logged"
late = [json.loads(l) for l in open(d / "J1/log.jsonl") if l.startswith('{"eval_update"')]
checks = [e["vs_ref"] for r in rows for e in r.get("evals", [])] + [e["vs_ref"] for e in late]
assert checks and all(x == x for x in checks), f"the in-training check failed: {checks}"
# The first update waits for its games from an empty start; the second collects while it trains, like every later one.
steady = 3600 * (rows[1]["wall_h"] - rows[0]["wall_h"])
first = 3600 * rows[0]["wall_h"]
proj = (200 * steady + 2 * first) / 3600 + 0.2   # two sessions: a slow first update each, plus set-up
res = {"first_update_s": round(first, 1), "second_update_s": round(steady, 1), "projected_h": round(proj, 2),
       "cap_h": cap, "pass": proj <= cap, "updates": rows}
(d / "test.json").write_text(json.dumps(res, indent=1))
print("[239k] test:", json.dumps({k: v for k, v in res.items() if k != "updates"}), flush=True)
PYEOF
  ;;
train1) arm J1 train1 23900 ;;
train2) arm J2 train2 23905 ;;
gate)
  T=$(find "$BASE/kaggle" -name test.json -path '*ktest*' | head -1)
  [ -n "$T" ] || { echo "no test.json under $BASE/kaggle" >&2; exit 1; }
  $PY - "$T" $MAX_H <<'PYEOF'
import json, sys
r = json.load(open(sys.argv[1]))
print({k: v for k, v in r.items() if k != "updates"})
sys.exit(0 if r["projected_h"] <= float(sys.argv[2]) else "projected past the cap: 239 stays on the Mac")
PYEOF
  ;;
land)
  a=${2:?J1 or J2}
  src=$(find "$BASE/kaggle" -path "*/$a/final.pt" -not -path '*ktest*' | xargs ls -t | head -1)
  src=$(dirname "$src")
  if [ -e "$BASE/$a" ]; then mv "$BASE/$a" "$BASE/$a.before-kaggle.$(date +%s)"; fi
  cp -R "$src" "$BASE/$a"
  ls "$BASE/$a/final.pt" "$BASE/$a/final.orgw" ;;
*) echo "usage: run_239k.sh box|test|gate|train1|train2|land J1|J2" >&2; exit 2 ;;
esac
