# Myr performance hill-climb

First goal: make the same c2 decisions faster on the deployment Mac. Keep
the network, rules, search limits, engine semantics and deal stream fixed.
Start from 0bfbe8a5. Compare each patch with the last retained build and
periodically with that original build. Never change the deployed crown here.

## Work in order

1. **Offline preparation.** Pin the c2 inputs, define a paired workload
   schedule and test scoring with synthetic measurements, including failures.
   Keep the [post-build check](../organic/speed_check.py) intact. It uses
   older bots and can update its own baseline. Its pass is insufficient
   evidence for a gain here.
2. **Prepare a replay runner.** On a complete checkout, verify the assets
   below, build one library with the [usual toolchain](../README.md) and
   record its hash, Git revision, compiler, flags, cards and hardware.
   Use [draw_decks](../organic/draw_decks.py) on the bo1-dec27 train split
   in fresh output directories. Draw once per set, shuffle once with seed
   64101, and partition by draft into development and untouched audit decks.
   Save and hash deck contents, deal order, seat swaps and seeds. Keep sealed
   decks out. Use [match_sets](../organic/match_sets.py) for c2 settings
   and [bench_368](../organic/bench_368.py) for fixed-deal collection.
   Replay both sets in search and raw modes. For inference replay a frozen
   batch of encoder outputs from both sets with the same batch sizes.
3. **Check equivalence before timing.** Compare each build to a golden
   replay. Hash ordered per-deal actions, legal options, terminal states and
   results, or exact output tensors for inference. Exclude clocks and process
   IDs. Fail on missing deals, crashes, refusals, trace differences or test
   failures. Check identical builds twice first. If traces vary, isolate
   nondeterminism before scoring. Run the affected Go and Python tests.
4. **Calibrate on the Mac.** Queue alone with timing_sensitive enabled.
   Pin cores, Go and BLAS threads and power mode. Warm each arm equally.
   Use fixed work, never timed cutoffs inside search. Exclude setup and
   profiling from timings. Alternate AB/BA within a complete block, rotate
   workloads, and measure elapsed ns for the same decisions, games or batches.
   Run independent A/A comparisons. If noise rivals 1%, increase work per
   block or raise the threshold before testing candidates. Inspect thermal
   drift and serial correlation. Profile representative c2 matches separately
   using the pprof switches in [run_254](../organic/run_254.sh), avoiding
   its historical build and a8 workload. Save CPU and allocation profiles.
5. **Try one patch at a time.** Follow [PROGRAM.md](PROGRAM.md). Aim for a
   15–30 s smoke, a 2–5 min screen, then a fresh 10–30 min confirmation.
   These are estimates. Fix sample sizes after calibration. Keep the full
   confirmation separate from selection data. Log failures as well as wins.
   After every five retained changes and at the end, replay untouched decks
   against the original revision. Investigate reversals before continuing.
6. **Automate only after a manual end-to-end trial.** Add an exclusive queue
   job, isolated worktrees, build and replay adapters, append-only ledger,
   timeout and crash recovery. Simulate a failure and a restart. Then pilot
   with an eight-hour cap or ten consecutive non-wins, whichever comes first.
   Report cumulative speedup measured directly, memory and regressions.
7. **Separate future experiments.** Spend saved latency on search settings
   only in a new strength experiment. Compare seats in the same games on
   open decks, then use the [crown plan](../organic/matches/crown-template.json)
   with fresh seeds on sealed decks. Follow its planned looks, average and
   per-set limits. Evaluate training changes separately by held-out strength
   per GPU-hour at matched checkpoints.

## Offline tools

From the repository root, using only Python's standard library:

    python3 perf/benchmark.py check
    python3 perf/benchmark.py schedule > /tmp/myr-schedule.json
    python3 -m unittest discover -s perf
    python3 perf/benchmark.py score /path/to/completed-schedule.json

Only step 1 is implemented here. No command above runs games or updates a
baseline. The asset check covers the pinned bot inputs and hashes of train
lists. It does not validate a compiled engine or deck completeness. The
public checkout lacks the bottom rule and full lists. Restore the matching
files on the benchmark machine and follow [pool checks](../organic/pools/README.md).
Do not substitute a different rule or use imagined opponents as training pools.

## Confirmation data contract

Keep the generated array in order. For each row replay its seed in the
specified arm order. Add two objects named `base` and `trial`, each shaped
like this illustrative record:

    {"ok": true, "units": 32, "elapsed_ns": 90000000,
     "trace": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}

The runner must check against the golden trace and expected count before
setting `ok`. The scorer only compares the two reported arms. Store metadata
and golden traces beside the schedule. A fixed seed identifies a deal stream
within a workload. Use separate streams for smoke and screen.

The provisional confirmation uses 12 complete blocks. Within each block
take log(base time / trial time), weighting FDN and MH3 search 30% each,
raw play 15% each and joint inference 10%. Exponentiate the mean and its
two-sided 95% Student t interval across blocks. This assumes independent,
approximately normal block scores. The interval describes one comparison,
without correction for repeated trials. Recalibrate if A/A violates those
assumptions. The timing gate requires at least 1.01× overall, a lower bound
above 1× and at most 2% geometric mean time growth on any workload.
Exit 0 means timing pass, 1 means no win, 2 means invalid input. No result
alone promotes a patch. Freeze weights and limits before the first trial.
