#!/bin/bash
# Exp 206: the whole code change on a running machine (organic/cloud/swap_206.py, prof2_206.py) in small, before the live Colab one.
#   box        Mac, light: 206's box plus this branch's files -> private Kaggle dataset mtg-rl-box-206s
#   rehearse   Kaggle GPU: the real watcher and trainer; 1. new code that can't start (must go back), 2. Nsight, py-spy and
#              the faster copy. Beside it, every 2 s, the Colab controller's own two questions: is it alive, what phase
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=organic/runs/206-long-horizon
BOX=$BASE/box
FILES="organic/train_a4.py organic/watch_206.py"
case "${1:-}" in
box)
  REV=${REV:?commit of the branch}
  T=$(mktemp -d /tmp/box206s.XXXXXX); trap 'rm -rf "$T"' EXIT
  mkdir -p "$T/mtg-rl/organic/cloud" "$T/mtg-rl/new/organic"
  for f in $FILES; do git show "$REV:$f" > "$T/mtg-rl/new/$f"; done
  for f in organic/run_206_swap.sh organic/cloud/swap_206.py organic/cloud/prof2_206.py; do git show "$REV:$f" > "$T/mtg-rl/$f"; done
  echo "swap_rev=$REV box=$(shasum -a 256 "$BOX/box.tar.gz" | cut -c1-16)" | tee "$T/mtg-rl/BUILD_INFO_SWAP"
  gzip -dc "$BOX/box.tar.gz" > "$T/box.tar"
  COPYFILE_DISABLE=1 tar -rf "$T/box.tar" -C "$T" mtg-rl
  gzip -c "$T/box.tar" > "$T/box.tar.gz"; rm "$T/box.tar"
  export TARBALL=$T/box.tar.gz DS_SLUG=mtg-rl-box-206s DS_TITLE="mtg-rl box 206s"
  bash organic/cloud/kaggle/push.sh dataset "$BOX/libs"
  D=$BOX bash organic/launch_kaggle_box.sh wait ;;
rehearse)
  cat BUILD_INFO_SWAP; W=$PWD; TOP=$(dirname "$W"); R=$W/$BASE/swap; RUN=$W/$BASE/run; mkdir -p "$R" "$RUN"
  export PY=$(command -v "${PY:-draft-zero/.venv/bin/python}") PROF_GAMES=${PROF_GAMES:-500}
  A8=organic/runs/170-retrain-corrected/pick/final.pt
  cp $A8 "$RUN/latest.pt"
  echo '{"games": 62065, "ckpt": "latest.pt", "seg": 3, "config": {"minibatch": 8192, "lr": 0.00015, "collectors": 3, "slots": 384}}' > "$RUN/progress.json"
  export VM_ARGS="--hours 2.5 --configs 1 --target 1000 --games ${GAMES:-400} --play-threads $(nproc)"
  setsid bash organic/run_206.sh vm >> "$RUN/supervisor.log" 2>&1 &
  printf %s $! > "$TOP/pid"
  $PY - "$TOP/pid" "$RUN/state.json" > "$R/controller.log" 2>&1 <<'PYEOF' &
import json, sys, time
from pathlib import Path
last = None
while True:
    try: ok = Path(f"/proc/{Path(sys.argv[1]).read_text()}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError: ok = False
    s = Path(sys.argv[2]); st = json.loads(s.read_text()) if s.exists() else {"phase": "starting"}
    now = ("alive" if ok else "GONE", st["phase"].replace(" ", "_") if st["phase"] in ("training", "starting") else "OVER:" + st["phase"], len(st.get("restarts", [])))
    if now != last: print(time.strftime("%H:%M:%S"), *now, flush=True); last = now
    time.sleep(2)
PYEOF
  C=$!; trap 'kill $C 2>/dev/null; kill -9 -$(cat "$TOP/pid") 2>/dev/null; pkill -9 -f "$RUN/seg" || true' EXIT
  rows() { cat "$RUN"/seg*/log.jsonl 2>/dev/null | grep -c '^{"update"' || true; }
  waitrows() { local n=$(($(rows) + $1)); for i in $(seq 1 180); do [ "$(rows)" -ge $n ] && return; sleep 5; done; tail -40 "$RUN/trainer.log" "$RUN/supervisor.log"; exit 1; }
  swap() {   # NAME PROFILE: files from $R/NAME-new
    D=$TOP/$1; mkdir -p "$D"; cp -r "$R/$1-new" "$D/new"; cp organic/cloud/swap_206.py organic/cloud/prof2_206.py "$D/"
    $PY - "$D" "$2" $FILES <<'PYEOF'
import hashlib, json, sys
from pathlib import Path
D, h = Path(sys.argv[1]), lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
(D / "plan.json").write_text(json.dumps({"files": {f: {"old": h(f), "new": h(D / "new" / f)} for f in sys.argv[3:]}, "profile": sys.argv[2] == "1",
    "env": {"FAST_GATHER": "2"}, "option": ["fast_gather", 2], "limits": {"floor": 1000, "start_s": 600, "back_s": 600, "deadline_s": 1500}}))
PYEOF
    rc=0; setsid $PY "$D/swap_206.py" run 2>&1 | tee "$R/$1.log" || rc=${PIPESTATUS[0]}
    cp "$D/swap.json" "$R/$1.json"; echo "[swap] $1: exit $rc"; }
  waitrows 2
  mkdir -p "$R/bad-new/organic" "$R/good-new"; cp new/organic/*.py "$R/bad-new/organic/"; sed -i '1i import made_up_module' "$R/bad-new/organic/train_a4.py"
  sed -i '/^from __future__/d' "$R/bad-new/organic/train_a4.py"
  swap bad 0
  [ $rc = 2 ] || { echo "the broken code should have gone back"; exit 1; }
  waitrows 1
  cp -r new/organic "$R/good-new/"
  swap good 1
  cp -r "$TOP/good/prof" "$TOP/good/prof.log" "$R/" 2>/dev/null || true
  waitrows 2
  $PY - "$R" "$RUN" > "$R/check.txt" <<'PYEOF' || rc=9
import json, sys, torch
from pathlib import Path
R, RUN = map(Path, sys.argv[1:])
a = torch.load(R.parent.parent.parent.parent.parent / "good/saved/latest.pt", map_location="cpu", weights_only=False)
b = torch.load(RUN / "latest.pt", map_location="cpu", weights_only=False)
s = [int(next(iter(x["extra"]["opt"]["state"].values()))["step"]) for x in (a, b)]
g = [json.loads(p.read_text())["games"] for p in (R.parent.parent.parent.parent.parent / "good/saved/progress.json", RUN / "progress.json")]
print("optimizer step", s, "games", g)
assert s[1] > s[0] > 0 and g[1] > g[0] > 62065
c = (R / "controller.log").read_text(); print(c)
assert "GONE" not in c and "OVER" not in c.replace("GONE", ""), "the controller would have closed the machine"
print("PASS")
PYEOF
  cat "$R/check.txt"; cat "$R/prof/summary.txt" "$R/prof/environment.txt" || true; ls -l "$R/prof" || true
  cp "$RUN"/*.log "$R/"; exit $rc ;;
*) echo "usage: $0 box|rehearse" >&2; exit 2 ;;
esac
