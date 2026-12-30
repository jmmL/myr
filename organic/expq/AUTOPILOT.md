# The queue without a standing thread

Any thread gives the Mac work by pushing a job file. The queue program checks it, runs it, applies the match rule that was
fixed beforehand, restarts what is safe to restart and publishes what happened. An hourly check passes on only what someone
needs to hear. A person or a thread is needed for approvals, write-ups and real failures.

Switch: `defaults.autopilot = {"remote": "private"}` in QUEUE.json, read every tick. `"submit": false` keeps everything but
the taking in of jobs. Without the switch the scheduler behaves as before.

## For a thread

    tools/queue status [TEXT]      tools/queue verdicts [TEXT]
    tools/queue hash PATH ...      tools/queue check FILE.json
    tools/queue submit FILE.json   tools/queue answer NAME
    tools/queue rehearse FILE.json tools/queue idle

1. Commit the code and the INDEX.tsv row on your `claude/...` branch of the private repo.
2. Write a job file. Its name becomes the submission's name, used once (a refused name may be sent again).
3. `tools/queue submit FILE.json` checks it, rehearses it, fills in the commit and pushes. The Mac looks every two minutes while awake.
4. `tools/queue answer NAME` gives "accepted", or every reason for the refusal. A file is taken whole or not at all.

```json
{"thread": "cmsg_...", "title": "Test the new opening rule",
 "jobs": [{"id": "314-fit", "exp_id": "2026-12-24_314_opening-rule", "resource": "mac-cpu", "cores": 10, "mem_gb": 6, "mem_from": {"job": "313-open"}, "wall_cap_h": 2,
           "description": "Fits the rule on 4,000 games.", "results": "organic/runs/314-opening-rule",
           "command": ["bash", "organic/run_314.sh", "fit"],
           "needs": [{"path": "organic/liborganic-305.dylib", "sha256": "?"}]}]}
```

`submit.py` lists every field and rule. The main ones:

- **Scripts.** Only `bash` or `python3` (or draft-zero's Python) with a script of ours that the named commit holds.
- **Limits.** Memory at most 10 GB (`local-light` 2), a time limit always, cores as booked. The memory and disk guards still apply.
- **Where the memory figure comes from.** Every Mac job except a `local-light` one says it in `mem_from`, or is refused:
  - `{"job": ID}`: an earlier job with the same script and resource that ran to its end and whose peak the queue measured. Book that peak and a tenth
    more; if this job takes more cores, as much more memory. The job may be in the same file, in `depends_on`: then it is checked before this one starts.
  - `{"measured_gb": 6.2, "how": "a cloud run of one full batch, all processes"}`: you measured it.
  - `{"first_run": true}`: this kind of job never ran. It books 10 GB and at most half an hour, and is there to be measured.
- **Results** go in one folder, `organic/runs/<name>`. Whatever else the job writes in its checkout is deleted at the end.
  A folder belongs to one experiment. Empty it if you must, but don't remove it: a job that does fails, with what it wrote saved in `rescued-...`.
- **Background work** ends with the script: whatever it leaves running is stopped.
- **Files git doesn't hold** (engines, networks, card data) are named in `needs` with their sha256, checked when submitted and
  again when the job starts. "?" is filled in if the board knows the hash; `tools/queue hash` asks the Mac for others.
- **The engine.** A job's checkout leaves out `gorge-organic/` (33,000 files). A job that builds or tests the engine says `"engine_source": "this commit"`
  and finds it there and as `gorge-src`. To build an engine from before it moved into top/main, name it: `{"branch": "gorge/...", "commit": full id}`;
  it comes from `gorge-dz` on the Mac and is `gorge-src` too, so old builds stay repeatable.
- **Libraries.** `builds_lib` names what a job builds, and `{"path", "from": JOB}` in a later job's `needs` uses it. A library is never replaced.
- **Kaggle packages.** One job packs into the results folder, a second with `upload` instead of a command has the queue upload it.
- **Temporary files.** `"temp": ["organic/runs/<name>/shards", "organic/runs/<name>/*.npz"]` names what nobody needs once the job is done:
  raw recordings, unpacked copies, build folders, in-between saves. The queue bins it soon after the job ends and deletes it a day later, but not while an
  unfinished job of the experiment, or one that waits for this job, could want it, nor what changed after the job ended. Networks (other than `ckpt/u00040.pt` saves),
  `.jsonl`, `.csv`, `.tsv` and `.md` files and names like final, results, scores, report or games are left alone.
- **Changing the plan.** `"do"` can disable a waiting job, release one its author held (`"approved": false`), move one, or retry a
  failed submitted job that spends nothing. It can't stop a running job or approve anything. It works only on jobs of the same thread, or of an
  experiment the file adds jobs to; if another thread owns the job, that thread is told.
- **Matches on both sets:** `match_sets.py jobs --submit` writes the whole file: package, upload, blocks and looks.

A held job (`"approved": false`) may say what it is waiting for, so the tracker can show it and flag it once that has happened:
`"waits_for": {"not_before": "2026-12-26T00:00:00Z", "after_job": ["ID"], "text": "..."}`. It only describes: it approves and holds nothing.

## Rehearsal

`tools/queue rehearse FILE.json`, which `submit` does too, lays out each job's checkout with the Mac's own code and looks there for every file that the job's
command, `env` and script name, and compares the hashes in `needs` with the board's. A wrong hash or commit stops `submit`; so does a file that no job of the
file has, unless you add `--anyway` because the job doesn't use it. It runs nothing, doesn't see paths put together from parts, and doesn't look into the programs that the script calls.

## Names and write-ups

- **A job file is refused unless each of its experiments has a plain name and one line** in `experiments/NAMES.json` at the named
  commit: `"327": {"name": "Predict the board's future", "about": "Also train the network to foresee how the board turns out."}`.
- **When an experiment's last job ends**, the Mac fills a draft report from its own records: when and where it ran, settings, the rule
  set beforehand and what the rule said. Start your report from it with `python3 organic/expq/writeup.py NNN`, add the verdict, delete
  the `UNWRITTEN` line, set `observed` and the status in INDEX.tsv, and get both onto `top/main`.
- **It stays owed** until that is done, whatever its status says: the tracker lists it, `experiments/audit.py` flags it and refuses to
  record a verdict ahead of the report, and once an hour the queue tells of anything newly owed, including docs that disagree with
  `organic/bots/current.json` (`tools/docs_check.py`).

## Idle time and running dry (`usage.py`)

- **Times.** On the board every job has `added` and `started`, a finished one also `utc`, its end.
- **Idle hours** a day (UTC) for the Mac and each Kaggle CPU session: `usage` on the board, `tools/queue idle`. The Mac counts as busy while a job uses its processor
  or GPU, not while a program only watches a cloud machine. Time in which the scheduler didn't run isn't counted; `watched_h` says how much was. Days before this
  was installed come from the scheduler's log and the Kaggle records, good to about ten minutes a job; a Kaggle part that was sent twice counts once.
- **RUNNING DRY** is told once when the Mac, or a Kaggle CPU session, will have nothing to do within two hours, with the waiting jobs that an approval, a release or a
  repair would set going, most work first. It is an estimate: job times as earlier jobs took them, matches taken to go on at their looks. `left` on the board.

## The Mac's copy (`pull.py`)

With `"pull": true` in `defaults.autopilot` the queue brings the Mac's folder up to the private `top/main` by itself, about every two minutes if there is something new.
Only a fast-forward, and only while no job runs on the Mac, none is being sent to Kaggle, nobody plays Battlesphere, and no paid job added by hand is approved and waiting.
Nothing local is overwritten: a changed, untracked or ignored file in the way stops it. INDEX.tsv, which the queue changes itself, is merged field by field.
In a report the queue writes only "Auto run log" and "Automated queue evidence": if nothing else in it was changed on the Mac, the finished report from `top/main` takes its
place and the Mac's version is kept in `organic/runs/queue-v2/reports/`. A changed LOCKS.tsv stops it. While Mac jobs follow each other without a gap it waits; `tools/queue status` says so.
What stops it is told once as MAC'S COPY. **A new version of the queue's own program isn't taken in**: that takes someone on the Mac
(`cd organic && python3 -m expq.pull --with-queue-program`, then `restart_runner.sh restart`). Commits after it wait too.

## Needing the Mac less

- **Colab on the board.** A running job that uses Colab has `colab`: `machine` (yes, none yet, none reported yet), GPU, progress line,
  units used and cap, `as_of`. It comes from the controller's status file, so it is as fresh as that; progress goes out every 10 minutes.
  A controller sent as a job file writes that file in its own checkout, so the board says "none reported yet" for it.
- **No machine.** `approve ID --retry-no-machine N` (N up to 5, on the Mac, with the approval) lets a Colab job start again when its
  controller exits 75: no machine was free. Each try waits for a machine as long as the first one did. The controller's unit cap counts
  all tries together: a controller sent as a job file must keep its unit ledger in its `results` folder, or each try starts at nothing.
  A job file can't set this, and `edit` can't either. It goes with its approval: a new `approve` without the flag, or a lost or
  lapsed approval, takes it away.
- **Giving way.** A job with `"give_way_min": N` that has been approved, with its dependencies done, for N minutes and still hasn't
  started holds no place any more: later jobs go ahead, and it starts when it fits. Its approval stays. **It can then wait
  without end** while shorter jobs keep overlapping, and nothing tells of it. The minutes also run while the Mac sleeps or the
  memory guard holds everything. It does nothing for Kaggle jobs, which never hold a place.
- **A limit with an end.** `exp_queue.py limit kaggle_cpu_sessions 4 --until 2026-12-26T00:00:00Z` ends by itself;
  The permanent value in `defaults.capacities` stays and comes back then. Without `--until`, `limit` sets the permanent value
  and drops a temporary one; `limit kaggle_cpu_sessions default` removes both now.

## Approval

Jobs that use Colab, Kaggle or Modal sign-ins (`uses`), Kaggle GPU hours, or more than 8 hours of the Mac wait. The board says so
and the hourly check reports it. Only a command on the Mac approves, after explicit approval:

    python3 organic/exp_queue.py approve ID
    python3 organic/exp_queue.py budget 319 --kaggle-cpu 380 --mac 0 --bot c1 --by "approver, 27 Dec"
    python3 organic/exp_queue.py approve ID --not-before 2026-12-26T00:00:00Z --after-job OTHER --if-verdict "READ-JOB=VERDICT"

With conditions, the queue approves the job once all of them hold. If one can no longer hold (the other job failed, or missed its gate), the
approval lapses and is reported. If the memory guard stops an approved job, it needs a new approval.
A job approved on the Mac stays tied to the commit it was submitted with.

**By experiment (`budget.py`).** `budget 319 --kaggle-cpu 380 --mac 0 --bot c1 --by "approver, 27 Dec"` gives 319 its hours at once, after explicit approval. It first says which waiting jobs that would approve; `--yes` does it.
- Its waiting jobs are approved by themselves, in queue order, while the hours used and promised stay within the cap: what ended Mac jobs took, and the full
  booking of all others (for Kaggle parts x hours). Earlier runs of a job that was retried count too, and a retry or a release that would go beyond the cap is not carried out. A job without a time limit is never covered. Without arguments `budget` lists all of them; so does the board.
- A pool without a number works as before; 0 keeps the experiment off it. A submitted job beyond the cap waits, whatever its kind.
- It never approves a job that uses a sign-in (Colab, Modal), a Kaggle GPU job without a bid, one its author or `edit ID approved=false` held, one the memory guard stopped, or one whose condition lapsed.

**A bot that goes out of use.** A job may say `"target_bot": "c1"` (matches from `match_sets.py jobs` do), or the budget says it for all jobs (`--bot`). When
`organic/bots/current.json` no longer has that bot, its waiting jobs are held, not closed, and one message says which. An approval given after that stands.
A name that was never in use on the Mac holds nothing.

**Order on the Kaggle GPU.** A submitted GPU job goes before waiting ones whose bid is worth less an hour (`tools/bid rank`), unless its file says `after`. `move` still changes it.

## What a submitted job can touch (`at_commit.py`, `jail.py`)

It runs from a fresh checkout of its commit in `queue-src/<job>`, removed afterwards. It can write there, in its results folder and
in the temporary folders. It can't change QUEUE.json, the queue program, other results or the home folder, can't read the home
folder outside this project, and has no network, not even to a server on the Mac itself. A job that downloads something, or starts a
local server and talks to it (the arena's checks), declares `"internet": true`; it still has no sign-ins. So a Colab or Kaggle call that the job didn't declare fails for want of a sign-in.

What this does not do:

- It stops mistakes, not an attacker. A job could, for example, leave a link in its results folder that later misleads a program run by the queue.
- macOS enforces it with `sandbox-exec`, which Apple calls deprecated. It can only be tested on the Mac: `python3 organic/expq/jail.py
  selftest`, online and with a sign-in to try to read. Until that passes, and again after each macOS or `jail.py` change, new job files are
  refused, and submitted jobs already in the queue wait. That is reported once.
- A program that starts a session of its own (`setsid`) can go on after its job ended, still inside the limits on files and network.
- The temporary folders stay writable, and jobs can read the whole project folder.
- Jobs approved for a cloud sign-in can read the home folder and use the network.
- Jobs added on the Mac the old way are not limited. Give one that costs money `"uses": [...]`, or a memory kill requeues it with its approval still on.

## Looks at a match (`looks.py`)

A job that reads results carries `look`: at how many pairs, which file it writes, which file holds the rule, and which blocks played
ahead to call off. The rule is fixed when the first block starts, also when it is in git: a later look with another version of the same file is
refused. A match that moves to another rule file isn't caught, so the reader of a verdict should check which file it names.
Send a match's looks in the same file as its blocks: the rule isn't fixed until a look is in the queue.
Each look counts once for an experiment, rule file and number of pairs. The result file must say how many pairs it read (`planned` or `pairs`),
and "play on" counts only at the planned number. The queue records verdict and numbers and says what happens next. A match that ends shows as done, not failed. A script that crashes, reads more pairs than planned,
or whose rule file changed gives no verdict and is a failure. Nothing else publishes a score: failure messages leave out log lines that could hold one.

## Failures

Restarted by itself, at most three times: a job marked `resumable` that was cut off, ran out of its own time (exit 3) or hit its time limit, as long as all its runs together stay within 8 hours.
The memory guard still requeues a job once; what waits behind it is no longer skipped. From the second time on the job is held, not disabled: it keeps its place, HELD is told
with what it booked and used, and it runs again only after `edit ID mem_gb=N` and `approve ID` on the Mac. Kaggle parts work as before. Everything else stops and is reported with its reason:
looks, gates, crashes, anything that costs money or waited for approval.
`exp_queue.py retry ID` resets a failed job with the jobs skipped because of it; `disable ID --replaced-by NEW` keeps an old one from being reset.

## Where things are

| What | Where |
|---|---|
| Job files | `experiments/submit/NAME.json` on the thread's branch |
| Board: status, answers, verdicts, events | `board.json` on branch `queue-control`, written by the Mac only |
| Daily copy of unfinished jobs | `queue.json`, same branch |
| The Mac's records | `organic/runs/queue-v2/`: `submissions.json`, `verdicts.json`, `frozen.json`, `built.json`, `hashes.json`, `board_events.json` |
| Hourly check | `watch.py`, run by `organic/cloud/kaggle/cloud_check.sh`: one `TELL:` line per result, finished experiment, failure, stall, refusal, approval or long absence |
| Idle hours | `organic/runs/queue-v2/usage.json` |
| Tests | `organic/test_autopilot.py`, `organic/test_queue_busy.py` |
