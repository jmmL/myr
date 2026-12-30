#!/bin/bash
# Exp 301: carry on 239's joint MH3 + Foundations training from J2, on Kaggle's free GPU.
#   box     Mac, light: J2, both training pools, the code and 206's Linux engine (29cf4b0607 + 295) -> dataset mtg-rl-box-301
#   test    Kaggle GPU: 6 updates with the larger steps, then 2 more in a second start from the first one's save -> test/test.json
#   train2  train on 303's engine, after a short bench that decides on its 512-bit network
#   train   Kaggle GPU: HOURS of training into $BASE/K. Goes on from the furthest save of K under $IN (an earlier session's
#           output, mounted with KERNEL_SOURCES), else from J2. Weights and optimizer state are saved every 5 updates.
#           STEPS=large: 8,192 rows a step at 1.5e-4 (206's setting); STEPS=small: 2,048 at 7.5e-5 (239's); a later session takes them from the save
#   land NAME KERNEL   Mac, light: a finished session's network -> $BASE/NAME
#   half    Mac: K1 vs J2, 5,000 pairs a set; fails, so the second session never runs, if either set is clearly worse
#   eval    Mac: K2 vs J2 on both sets and vs a7 on Foundations; verdict by the report's rule
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=${BASE:-organic/runs/301-mh3-joint-more}
J2=organic/runs/239-mh3-joint/J2/final.pt
A7X=organic/runs/239-mh3-joint/a7-x-fbm/final.pt
MH3=draft-zero/data/gorge-mh3/pool.tsv
FDN=draft-zero/data/gorge/pool.tsv
PY=${PY:-draft-zero/.venv/bin/python}
IN=${IN:-/kaggle/input}
export ORGANIC_SET=fdnblbmh3 ORGANIC_PLCTR=1

furthest() {  # "updates-done file" of K's furthest save under $1, or nothing
  $PY - "$1" <<'PYEOF'
import json, sys
from pathlib import Path
best = None
for r in Path(sys.argv[1]).rglob("K/resume.json"):
    if "test" in r.relative_to(sys.argv[1]).parts:
        continue
    before, d = json.loads(r.read_text())["before"], r.parent
    c = [(before + int(p.stem[1:]) + 1, str(p)) for p in d.glob("ckpt/u*.pt")]
    if (d / "final.pt").exists() and (d / "log.jsonl").exists():
        c.append((before + sum(x.startswith('{"update"') for x in open(d / "log.jsonl")), str(d / "final.pt")))
    best = max([*c, *([best] if best else [])], default=None)
if best:
    print(*best)
PYEOF
}

train() {  # from $IN or J2 into $BASE/K
  local n=0 c="" mb lr was
  read -r n c <<< "$(furthest "$IN")" || true
  n=${n:-0}
  if [ -n "$c" ]; then   # an earlier session's steps, never others
    was=$(find "$(dirname "$c")" "$(dirname "$c")/.." -maxdepth 1 -name resume.json | head -1); was=$($PY -c 'import json, sys; print(json.load(open(sys.argv[1]))["steps"])' "$was")
    [ "${STEPS:-$was}" = "$was" ] || { echo "the save was trained with $was steps, not $STEPS" >&2; exit 2; }
    STEPS=$was
  fi
  case "${STEPS:?large or small}" in large) mb=8192 lr=1.5e-4 ;; small) mb=2048 lr=7.5e-5 ;; *) exit 2 ;; esac
  export ORGANIC_GONET=vec
  c=${c:-$J2}
  local R=$BASE/K; rm -rf "$R"; mkdir -p "$R" "$BASE/init"
  cp "$c" "$BASE/init/init.pt"; export_pt "$BASE/init/init.pt"
  local seed=$((301000 + n))   # new deals in every session
  echo "{\"before\": $n, \"from\": \"$c\", \"seed\": $seed, \"steps\": \"$STEPS\"}" | tee "$R/resume.json"
  local ev=cuda; [ "$($PY -c 'import torch; print(torch.cuda.device_count())')" -ge 2 ] && ev=cuda:1
  $PY - "$R" <<'PYEOF' &
# Stops the trainer after its current update if a number is no longer finite or move entropy is over 35% from J2's 0.255.
import json, math, os, sys, time
from pathlib import Path
d, parent = Path(sys.argv[1]), os.getppid()
while os.getppid() == parent:
    f = d / "log.jsonl"
    for x in (f.read_text().splitlines() if f.exists() else []):
        if not x.startswith('{"update"') or not x.endswith("}"):
            continue
        r = json.loads(x)
        bad = [k for k in ("v_loss", "entropy", "kl", "pi_loss") if not math.isfinite(r[k])]
        if bad or abs(r["entropy"] / 0.255 - 1) > 0.35:
            (d / "STOPPED").write_text(f"update {r['update']}: not finite {bad}, entropy {r['entropy']}\n")
            (d / "STOP").touch()
            sys.exit()
    time.sleep(20)
PYEOF
  local w=$!
  CORES=${CORES:-4} $PY organic/train_a4.py --run "$R" --init "$BASE/init/init.pt" --init-go "$BASE/init/init.orgw" \
    --deck-pool $MH3 --deck-pool2 $FDN --share2 0.5 --games ${GAMES:-2000} --slots ${SLOTS:-256} --collectors 1 --collectors2 1 \
    --vf 1.0 --lam 0.95 --epochs 2 --ent 0.01 --minibatch $mb --lr $lr --len-chunks 8 --train-device ${TRAIN_DEVICE:-cuda} --eval-device ${EVAL_DEVICE:-$ev} \
    --data-device --chunk-backward --lean-rows --fused-adam --nb-copies --sdpa --eval-every 5 --ckpt-tail 1 --eval-pairs ${EVAL_PAIRS:-100} --eval-seed 30190 \
    --plateau 100000 --updates ${UPDATES:-100000} --hours "${HOURS:?}" --cpu-hours 60 --seed $seed
  kill $w 2>/dev/null || true; wait $w 2>/dev/null || true
  [ ! -f "$R/STOPPED" ] || { cat "$R/STOPPED" >&2; exit 3; }
  [ -f "$R/final.pt" ] || { echo "no final.pt" >&2; exit 1; }
  echo "[301] $((n + $(grep -c '^{"update"' "$R/log.jsonl"))) updates since J2"
}

export_pt() {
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
print("[301] exported", export(load(sys.argv[1], env.spec, env.cards()).eval(), Path(sys.argv[1]).with_suffix(".orgw")))
PYEOF
}

match() {  # tag net opp pairs seed out [pool]
  MATCH_DECK_POOL=${7:-} ; [ -n "$MATCH_DECK_POOL" ] && export MATCH_DECK_POOL || unset MATCH_DECK_POOL
  CORES=${CORES:-8} bash organic/raw_match.sh "$1" "$2" "$3" "$4" "$5" "$6"
}

case "${1:-}" in
box)
  # another Linux engine for a later session: ENGINE=dir/name (.tgz, .sha256, .rev) SLUG=mtg-rl-box-301b, then DS_SLUG in that job's env
  E=${ENGINE:-organic/runs/206-long-horizon/box/engine206}
  ( cd "$(dirname "$E")" && shasum -a 256 -c "$(basename "$E").sha256" )
  T=$(mktemp -d /tmp/box301.XXXXXX); trap 'rm -rf "$T"' EXIT
  S=$T/mtg-rl; mkdir -p "$S/organic/cloud" "$S/gorge-organic"
  tar -xzf "$E.tgz" -C "$T"
  mv "$T/base/libs" "$T/libs"; mv "$T/base/cards" "$S/gorge-organic/.cards"
  [ -f "$T/libs/liborganic-torch.so" ] || cp "$T/libs/liborganic.so" "$T/libs/liborganic-torch.so"
  mkdir -p "$S/organic/card_rows"; cp organic/card_rows/*.npz "$S/organic/card_rows/"
  cp organic/*.py organic/raw_match.sh organic/run_30[124].sh organic/kaggle_tee.sh "$S/organic/"; cp organic/cloud/*.sh "$S/organic/cloud/"
  copy() { mkdir -p "$S/$(dirname "$1")"; cp -L "$1" "$S/$1"; }
  copy $J2; copy ${J2%.pt}.orgw; copy organic/runs/280-searched-anchors/crown_decks.tsv
  pool() {
    local p=draft-zero/data/$1; mkdir -p "$S/$p/decks"
    awk -F'\t' -v re="^($2)\$" 'NR == 1 || $2 ~ re' "$p/pool.tsv" > "$S/$p/pool.tsv"
    awk -F'\t' 'NR > 1 {print $1 ".json"}' "$S/$p/pool.tsv" > "$T/decks.txt"
    tar -C "$p/decks" -chf - -T "$T/decks.txt" | tar -C "$S/$p/decks" -xf -
    echo "$1: $(wc -l < "$T/decks.txt" | tr -d ' ') decks"
  }
  pool gorge-mh3 'train|eval'; pool gorge train   # eval: the small checks during training, as in 239
  { echo "packed_utc=$(date -u +%Y-%m-%dT%H:%M:%SZ)"; echo "gorge_organic=$(cat "$E.rev")"; echo "mtg_rl=$(git rev-parse HEAD)"; echo "model=j2"; } | tee "$S/BUILD_INFO"
  COPYFILE_DISABLE=1 tar -czf "$T/box.tar.gz" -C "$T" mtg-rl; ls -lh "$T/box.tar.gz"
  mkdir -p "$BASE"
  [ -z "${NO_UPLOAD:-}" ] || { cp "$T/box.tar.gz" "$BASE/"; exit 0; }
  export TARBALL=$T/box.tar.gz DS_SLUG=${SLUG:-mtg-rl-box-301}; export DS_TITLE="mtg-rl box ${DS_SLUG#mtg-rl-box-}"
  bash organic/cloud/kaggle/push.sh dataset "$T/libs"
  D=$BASE DS_SLUG=$DS_SLUG bash organic/launch_kaggle_box.sh wait ;;
test)
  O=$BASE/test; mkdir -p "$O"; export STEPS=large HOURS=0.4
  ( BASE=$O/one IN=/nonexistent UPDATES=6; train )
  ( BASE=$O/two IN=$O/one UPDATES=2; train )
  $PY - "$O" <<'PYEOF'
import json, sys, torch
from pathlib import Path
o = Path(sys.argv[1]); R = {}
for k in ("one", "two"):
    d = o / k / "K"
    R[k] = {"log": [json.loads(x) for x in open(d / "log.jsonl") if x.startswith('{"update"')], "before": json.loads((d / "resume.json").read_text())["before"]}
    s = torch.load(d / "final.pt", map_location="cpu", weights_only=False)["extra"]["opt"]
    R[k]["step"], R[k]["lr"] = int(next(iter(s["state"].values()))["step"]), s["param_groups"][0]["lr"]
a, b = R["one"]["log"], R["two"]["log"]
start = 237266   # J2's optimizer step count
sec = 3600 * (a[5]["wall_h"] - a[0]["wall_h"]) / 5
kl = [r["kl"] for r in a + b]
c = {"second start goes on from the first": R["two"]["before"] == 6 and len(b) == 2 and start < R["one"]["step"] < R["two"]["step"],
     "step size as asked": R["two"]["lr"] == 1.5e-4, "half the games are MH3": all(abs(r["games_by_env"]["self"] / r["games"] - .5) < .1 for r in a[:1])}
out = {"pass": all(c.values()), "checks": c, "seconds_an_update": round(sec, 1), "games_an_hour": round(2000 * 3600 / sec), "239_games_an_hour": 61000,
       "large steps are at least 1.4x as fast": 2000 * 3600 / sec >= 1.4 * 61000, "mean kl at most 0.015": sum(kl) / len(kl) <= 0.015, "kl": kl, "entropy": [r["entropy"] for r in a + b], "steps": [start, R["one"]["step"], R["two"]["step"]],
       "wait_s": [r["wait_s"] for r in a + b], "train_s": [r["train_s"] for r in a + b], "gpu": torch.cuda.get_device_name(0)}
(o / "test.json").write_text(json.dumps(out, indent=1)); print("[301] test:", json.dumps(out), flush=True)
sys.exit(0 if out["pass"] else 1)
PYEOF
  ;;
train) train ;;
train2)  # session 2 with 303's engine: a 3 to 5 min bench decides whether the 512-bit network is on; 302's switch always is
  export ORGANIC_LEANROW=1 ; B=$BASE/bench303 ; want=02a178c11df52c1ee6055a51498f7d8b
  SWITCH=ORGANIC_AVX512 O=$B timeout -k 20 480 bash organic/run_302.sh bench && ok=1 || ok=0
  off=$(sed -n 's/.*"hash": "\([0-9a-f]*\)".*/\1/p' "$B/bench_off1.log" 2>/dev/null || true)
  on=$(cat "$B"/bench_on?.log 2>/dev/null | sed -n 's/.*"hash": "\([0-9a-f]*\)".*/\1/p' | sort -u || true)
  # the rows every engine so far gave for this bench (exp 302): anything else means a wrong engine or box, so don't train
  [ -z "$off" ] || [ "$off" = "$want" ] || { echo "[301] STOP: with the switch off the bench's rows have hash '$off', not $want" >&2; exit 3; }
  [ -z "$on" ] || [ "$on" = "$want" ] || { echo "[301] ALARM: the 512-bit network changes the rows: $on" >&2; ok=0; }
  [ $ok = 0 ] || export ORGANIC_AVX512=1
  echo "[301] session 2 trains with ORGANIC_LEANROW=1 ORGANIC_AVX512=${ORGANIC_AVX512:-0}"
  train ;;
land)
  n=${2:?NAME} ; read -r u f <<< "$(furthest "$BASE/kaggle/${3:?KERNEL}")"
  mkdir -p "$BASE/$n"; cp "$f" "$BASE/$n/final.pt"; cp "$(dirname "$f")/log.jsonl" "$BASE/$n/" 2>/dev/null || cp "$(dirname "$f")/../log.jsonl" "$BASE/$n/"
  echo "{\"updates\": $u, \"games\": $((u * 2000)), \"file\": \"$f\"}" | tee "$BASE/$n/land.json" ;;
half|eval)
  export ORGANIC_LIB=${ORGANIC_LIB:-organic/liborganic-239.dylib}; unset ORGANIC_GONET
  O=$BASE/$1
  if [ "$1" = half ]; then
    match mh3 "$BASE/K1/final.pt" $J2 5000 30101 "$O" $MH3; match fdn "$BASE/K1/final.pt" $J2 5000 30102 "$O"
  else
    match mh3 "$BASE/K2/final.pt" $J2 10000 30103 "$O" $MH3; match fdn "$BASE/K2/final.pt" $J2 10000 30104 "$O"
    match fdn_vs_a7 "$BASE/K2/final.pt" $A7X 20000 30105 "$O"
  fi
  $PY - "$O" "$1" <<'PYEOF'
import json, sys
from pathlib import Path
o, what = Path(sys.argv[1]), sys.argv[2]
r = {p.name.rsplit("_s", 1)[0]: json.loads(p.read_text()) for p in o.glob("*_s301??.json")}
lo, hi = ({k: v["score"] + s * v["ci95"] for k, v in r.items()} for s in (-1, 1))
if what == "half":
    ok = hi["mh3"] >= 0.50 and hi["fdn"] >= 0.49
else:
    ok = lo["mh3"] > 0.50 and lo["fdn"] > 0.49 and lo["fdn_vs_a7"] > 0.49
for k, v in r.items():
    print(f"[301] {what} {k}: {v['score']:.4f} +- {v['ci95']:.4f} ({v['pairs']} pairs)")
(o / "result.json").write_text(json.dumps({"pass": ok, **r}, indent=1)); print("[301]", what, "PASS" if ok else "FAIL")
sys.exit(0 if ok or what == "eval" else 1)
PYEOF
  ;;
*) echo "usage: run_301.sh box|test|train|land|half|eval" >&2; exit 2 ;;
esac
