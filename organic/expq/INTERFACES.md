# organic/expq: module map and frozen contracts (exp 171, phase 0)

The experiment queue, split out of the single-file `organic/exp_queue.py` (exp 137). `exp_queue.py` stays as a facade:
it re-exports every name it had and still runs as `python3 organic/exp_queue.py ...`. Plan and review:
[experiments/2026-12-14_171_queue-packing-rewrite.md](../../experiments/2026-12-14_171_queue-packing-rewrite.md)
(§8 overrides earlier sections).

The package is called `expq`, not `queue`: `organic/` is on `sys.path` for every script, and a package named `queue`
would shadow the standard library's `queue` module.

## Module map and phase 1 owners

Each builder edits only its own files. `interfaces.py`, `gates.py`, `__init__.py`, this file and the facade belong to
the lead; change them only by agreement.

| Module | Holds today | Phase 1 owner and job |
|---|---|---|
| `store.py` | paths (`ROOT`, `DEFAULT_*`), `load_queue`, `save_queue`, `atomic_write`, `file_lock`, `mutate_queue`, `claim_job`, `save_job`, `cascade_skips`, `deps_satisfied`, `is_foreign`, field-ownership sets, test-mode guard | **store + CLI builder**: `patch_runtime`, `add_job`, `edit_job`, `move_job`, `RunnerPidLock` (stubs with frozen signatures), interleaving test |
| `cli.py` | argparse, `--status`, `--dry-run`, locked `--approve` / `--reset`, `print_status`, `guard_args` | **store + CLI builder**: subcommands `run`, `add`, `edit`, `move`, `approve`, `reset`, `disable`, `drain`, `stop`, `--plan-only`; legacy flags keep working |
| `planner.py` | legacy `select_next_job`, `EXCLUSIVE_RESOURCES`; `plan()` stub | **planner builder**: `plan(state, now)` with simulated-clock tests |
| `local.py` | `run_local_process` (legacy loop), `build_command`, `terminate_process_group`, `newest_mtime`; `LocalAdapter` stub | **local builder**: `LocalAdapter` |
| `locks.py` | `read_locks`, `write_locks`, `active_lock_conflicts`, `LockHandle` | **local builder**: core-aware claims (`mac-cpu 2/10`), row identity by attempt |
| `kaggle.py` | legacy `run_kaggle_job`, `KAGGLE_PUSH`; `KaggleAdapter` stub | **cloud builder**: `KaggleAdapter` (shards, adoption by slug) |
| `modal.py` | `ModalAdapter` stub (disabled) | **cloud builder**: stub + tests, stays disabled |
| `gates.py` | `OPS`, `evaluate_gate`, `aggregate_playout_jsonl` | lead (frozen: gate outcomes steer live jobs) |
| `scheduler.py` | legacy `execute_job`, `run_serial`, `record_audit_note` | lead, phase 2: the packing loop |
| `interfaces.py` | the dataclasses and `Adapter` ABC below | lead (frozen) |
| `testing.py` | `QueueEnv` test harness | lead; builders may add helpers in their own test files |

Import direction (no cycles): `store` <- `locks` <- `planner`; `store` <- `gates`; `interfaces` <- `planner`,
`local`, `kaggle`, `modal`; everything <- `scheduler` <- `cli` <- facade.

## Interface 1: the planner

```python
from expq.interfaces import QueueState, Plan
def plan(state: QueueState, now: float) -> Plan: ...
```

Pure: no I/O, no clock reads, no randomness. The scheduler builds `QueueState` each tick from `QUEUE.json`, `LOCKS.tsv`,
adapter polls and host probes, then carries out the `Plan`.

- `QueueState(jobs, capacities, running, foreign, host, run_unapproved, only, draining)`
  - `jobs`: `JobView(id, order, spec, runtime, est_wall_s, blocked)` for every job in file order. `spec` and `runtime`
    split the job dict by `store.RUNTIME_FIELDS`. `blocked` carries reasons the planner can't see (a non-queue lock
    conflict, a stale build, a live legacy runner owning that id prefix).
  - `capacities`: `Capacities()` defaults: Mac several cores, 13 GB, 4 match processes, 2 light slots (0.5 core each),
    1 npu side slot, 1 gpu side slot, 5 Kaggle CPU sessions, 1 Kaggle GPU session, Modal disabled.
  - `running`: `Allocation`s of our own running jobs (cores, mem_gb, match_procs, slots, exclusive, started_at,
    cap_end_at, live_procs, peak_procs).
  - `foreign`: `Allocation(foreign=True)` for running jobs with no `attempt_id` and for non-queue `LOCKS.tsv` rows that
    claim CPU (a whole-Mac claim is `exclusive=True`). They count as busy and are never planned for.
  - `host`: `HostState(mem_pressure, mem_pressure_warn_since, thermal, swapouts_rising, cpu_speed_limited)`.
- `Plan(starts, reservations, notes)`
  - `Start(job_id, alloc, shards)`: start now with this allocation; Kaggle `shards` = shard indices to push now.
  - `Reservation(job_id, resource, at, cores, mem_gb, match_procs, slots)`: conservative backfill promise.
  - `notes`: human-readable reasons, printed by `--plan-only`.

Rules the planner must follow (§2.3-2.6, §8):
- File order is the priority. Optional `priority` reorders only among ready jobs.
- A `mac-cpu` job that declares neither `cores` nor `mem_gb` takes the whole Mac and runs alone (today's behaviour).
  `exclusive: true` always runs alone. `mac-gpu` is exclusive.
- At most `match_procs` play-out match processes in total across Mac jobs.
- Light jobs get their own slots but wait behind `exclusive` timing jobs.
- Side slots (`mac-npu`, `mac-gpu-side`): one each, beside CPU jobs, no CPU lock claim.
- Conservative backfill judged by **wall cap**, not estimates.
- Straggler release (`shrinks: true`, `cores_per_proc`): only after the job's peak process count, debounced.
- No new starts under memory pressure (warn or worse) or thermal serious or worse.
- Kaggle: one shard per free session, shared by all Kaggle jobs; the session cap is a back-off, not an error.

## Interface 2: adapters

```python
class Adapter(ABC):
    name: str; resources: tuple[str, ...]
    def start(self, job, alloc) -> StartResult      # ok, runtime patch, reason
    def poll(self, job) -> PollResult               # state running|exited|lost, runtime patch, live_procs, last_activity
    def collect(self, job) -> CollectResult         # rc, reason, runtime patch (after poll says exited)
    def stop(self, job, reason, leave_running=False) -> None
    def adopt(self, job) -> AdoptResult             # adopted?, runtime patch, reason ("orphaned: <log tail>")
```

- Methods return quickly; slow pushes and downloads run off the main loop inside the adapter.
- Adapters never write `QUEUE.json`. They return **runtime patches** (keys in `store.RUNTIME_FIELDS` only); the
  scheduler persists them with `store.patch_runtime` under the attempt id. `LocalAdapter` writes its own `LOCKS.tsv`
  rows, and only through `locks.py`.
- The scheduler evaluates the gate (`gates.evaluate_gate`) after `collect`, and writes the terminal status.
- Implementations: `LocalAdapter` (mac-cpu, mac-gpu, mac-npu, mac-gpu-side, local-light), `KaggleAdapter`
  (kaggle-cpu, kaggle-gpu), `ModalAdapter` (modal-cpu, modal-gpu; disabled).
- Test mode (`QUEUE_TEST=1`): adapters must refuse the real `push.sh`, `kaggle` and `modal` binaries and use stubs.

## Job fields

File format: one `experiments/QUEUE.json`, `{"defaults": {...}, "jobs": [...]}`. All new fields are optional; a job
without them behaves exactly as today. The old runner ignores fields it doesn't know.

**Status strings stay exactly as today:** `pending`, `running`, `done`, `failed`, `skipped`, `disabled`. Detail goes
in `fail_reason` / `skip_reason` (e.g. `failed` + `fail_reason: "side_guard"`, `"stale_build"`, `"orphaned: ..."`).

### Spec fields (written by people and other sessions, under the lock)

| Field | Existing / new | Meaning |
|---|---|---|
| `id`, `exp_id`, `stage`, `description` | existing | identity; `stage` defaults to `id` |
| `command` (list or string), `cwd`, `env` | existing | what runs; a string runs under `bash -c` |
| `resource` | existing | see `interfaces.Resource`; default `mac-cpu` |
| `approved` | existing | legacy filter; no longer used to split runners |
| `depends_on`, `gate` | existing | deps must be `done` with a passing gate; gate sources `json`, `jsonl_last`, `jsonl_agg` (lenient unless `"strict": true`), `pair_jsonl`, `stdout_regex` |
| `wall_cap_h`, `cpu_cap_h`, `stall_min`, `heartbeat_s`, `accept_cap_exit` | existing | caps and watchdog |
| `log_path`, `watch_paths`, `use_run_logged`, `record_audit_note` | existing | logging |
| `track`, `owner`, `scope_paths`, `cpu_claim`, `acquire_lock` | existing | LOCKS.tsv row |
| `exclusive` | existing | runs alone; default true for `mac-cpu` / `mac-gpu` |
| `kaggle` | existing | `{mode, slug_prefix, shards, total_pairs, hours, seed, out_dir, extra_env}` |
| `cores`, `mem_gb` | new | Mac packing; absent both = whole Mac |
| `match_procs` | new | play-out match processes the job runs (cap 4 in total) |
| `shrinks`, `cores_per_proc` | new | straggler release opt-in |
| `priority` | new | reorders among ready jobs only |
| `build` | new | `{"dir", "manifest_sha256"}`; `tools/mtg.py verify-build` before start, else `failed` + `stale_build` |
| `cost_cap_usd` | new | Modal: hard cap, lives in the Modal function's timeout |
| `approved_cost_usd` | new, protected | set only by explicit approval, never by a generic `edit` |

### Runtime fields (written by the scheduler only; `store.RUNTIME_FIELDS`)

`status`, `attempt_id`, `pid`, `pgid`, `started_utc`, `finished_utc`, `wall_s`, `cpu_s`, `exit_code`, `gate_result`,
`fail_reason`, `skip_reason`, `handoff_s`, `shards_state`.

A save patches only its own fields on the current file (`mutate_queue`: lock, reload, change, atomic replace), so a
spec edit and a runtime save can never undo each other. `claim_job` claims only a job still `pending` and identical
to the snapshot (job specs are re-read at claim time); finishes are written only if the `attempt_id` still matches,
and a dropped result is logged as a WARNING on stderr.

## The foreign-job rule

A job with `status: "running"` and **no `attempt_id`** was started by another (legacy) runner, e.g. `158-L` under the
`--only 158- --run-unapproved` runner. The new scheduler:
- never adopts, fails, resets or restarts it;
- counts its resources as busy (`QueueState.foreign`);
- does not claim any job with that runner's id prefix while that runner's pid lives.
`store.is_foreign(job)` is the test. The legacy runner finishes it itself: its `save_job` writes only that job, under the lock.

## Test mode

`QUEUE_TEST=1` (set for every test under `organic/` by `organic/conftest.py`, and by `expq.testing.QueueEnv`):
- `store.atomic_write` and `store.file_lock` refuse any path inside the live checkout's `experiments/` (or the live
  root itself); the live root is `~/Projects/mtg-rl`, overridable with `QUEUE_LIVE_ROOT`.
- The CLI refuses live `--queue`, `--locks-file`, `--audit-lock`, `--root` for the paths each action uses.
- `kaggle.run_kaggle_job` refuses the live checkout's `push.sh`.
- Use `expq.testing.QueueEnv.create(tmp_path, jobs=[...])` and `env.argv(...)` to build temp paths.

## Sharing Kaggle with the cloud (`kshare.py`, `kcloud.py`)

An hourly cloud check starts waiting Kaggle shards while the Mac is asleep, offline or shut down. `kshare.py` holds the
record both sides use: one JSON file on the `queue-control` branch of the private repo, written only by compare-and-swap.

- **Rule:** nobody pushes a shard without holding its claim, and neither side takes over the other's claim (one
  exception below). A Mac that wakes in the middle of a cloud check finds the claim and polls that kernel instead.
  If GitHub can't be reached, nothing is pushed.
- **Switch (Mac):** `defaults.kaggle_share: {"remote": "private"}` in `QUEUE.json`, re-read every tick. Absent = off, and
  the scheduler behaves exactly as before. Before switching off, stop the cloud's scheduled task, or it may start shards
  the Mac no longer claims.
- **Brief wake-ups:** the Mac publishes and claims only after its scheduler has been awake for 90 s (each gap between
  ticks counts for at most 30 s, and a gap over 3 minutes starts again), so a sleeping Mac that wakes for a few seconds doesn't look in charge. The first Kaggle push after a
  start or a wake-up waits that long too.
- **Published by the Mac:** pending and running Kaggle jobs (only `kshare.JOB_FIELDS`), on change and every 10 minutes.
  The cloud acts only when that is more than 25 minutes old. An edit made while the scheduler is stopped isn't seen.
- **Cloud:** `KAGGLE_USERNAME=... organic/cloud/kaggle/cloud_check.sh [--dry-run]`. Same planner and push code; never
  replays a name that exists, never runs gates or unlocks dependants, and refuses to push if `push.sh` or
  `run_kaggle.py` differ from the Mac's. The Mac collects every shard itself.
- **A shard stays claimed but never shows up on Kaggle:** the cloud clears its own such claims after 45 minutes, and
  the Mac clears one after 3 hours if Kaggle has no such name. The Mac's own claims are retried by the Mac.
- **The scheduler stops right after a push:** the claim says the name was new, so on restart the Mac collects that kernel
  even if it has already finished, instead of pushing again.
- `push.sh kernel` run by hand and the legacy serial runner make no claims, so don't use them on a queued job's names.

## Jobs from other threads, verdicts and status (`autopilot.py`)

See [AUTOPILOT.md](AUTOPILOT.md). Hooks in the scheduler: `before` and `after` in `tick`, `ended`/`restart`/`verdict` in `_finish`, `on_event` in
`emit_event`. All do nothing unless `defaults.autopilot` is set. New spec fields: `submitted`, `commit`, `run`, `run_env`, `results`, `needs`, `look`,
`expect`, `resumable`, `needs_approval`, `held_by_author`, `approve_when`, `replaced_by`, `thread`, `thread_title`.
