# Source from a run script:  . organic/kaggle_tee.sh
# run_tagged TAG LOG cmd...  runs cmd with its output appended to LOG *and* streamed to stdout, each line prefixed
# "[TAG] ", so the Kaggle session log (which the tracker streams live) shows every arm. Returns cmd's exit code.
# (Rule, 2026-12-15: Kaggle run scripts never send a trainer's or match's output only to a file.)
export PYTHONUNBUFFERED=1
run_tagged() {
  local tag=$1 log=$2; shift 2
  ( set -o pipefail; "$@" 2>&1 | tee -a "$log" | sed -u "s/^/[$tag] /" )
}
