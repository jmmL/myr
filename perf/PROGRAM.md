# Instructions for a measured engine trial

Start only with a calibrated runner, fixed budget and clean experimental
worktree. Keep the evaluator and reference binaries outside the editable tree.
Record the parent SHA and a hypothesis tied to the latest real profile.
Change one hotspot in the simulator, encoder, search implementation or
inference code. Never change fixtures, thresholds, work counts, search
settings, bot files or expected outputs to improve a score.

Run equivalence checks before screening. Stop a trial early on any error or
trace mismatch. Confirm promising screens with fresh paired blocks. Inspect
per-workload times, peak RSS and the diff. A timing pass requires review
of memory, maintainability and correctness before retention. Keep only
reviewed wins on the trial branch. Leave the champion and main untouched.

Append one JSON line per attempt outside the disposable worktree, including
UTC, parent and trial SHAs, hypothesis, profile, input and binary hashes,
machine settings, raw result path, test outcomes, peak RSS, score, interval,
decision and reason. On restart verify the last retained SHA and remaining
budget. Count timeouts and inconclusive results as non-wins. Stop on invalid
baseline, exhausted budget, ten consecutive non-wins or failed audit.
