# Queue visualiser (read-only)

A local page for the experiment queue (`experiments/QUEUE.json`, run by `organic/exp_queue.py`).

```bash
python3 tools/queueviz/server.py          # then open http://127.0.0.1:8765/
```

The server keeps one cached snapshot and rebuilds it in the background: at most every 2 minutes, and only while a
page is open (the Kaggle-log and Modal pollers pause too after 10 minutes with no viewer). The page polls every
2 minutes while its tab is visible; **↻ Refresh** asks for a rebuild now (ignored if the snapshot is under 20 s
old). The stamp shows how long the last build took. Old experiments' result scans are cached for an hour.
`server.py --profile FILE` profiles one build; `tools/queueviz/restart.sh` restarts it on the Mac (a light queue job).

**Only the queue says what is running.** A job or experiment shows as running only if the queue's records say so (or
Modal's own app list, for work there). The experiment log, `explain.json` and Colab's status file cannot make anything
show as running, and a finished job's unused Kaggle sessions are not forecast.

**Staying current.** It reads the queue's own files, so no program or agent has to feed it. A red bar across the top
says when the data is old: the latest rebuild failed or hangs, none has finished for 10 minutes, or the tracker does
not answer. One experiment's unreadable results cost only that experiment's plot (listed under "Check"). After a pull
or merge changes its code, the running server restarts itself (within half a minute; `index.html` is read on every
request). launchd restarts it if it dies.

Tabs: **Now** (one row per experiment, running / up next / waiting and what each waits for; click for its steps),
**Timeline** (bars per machine and the idle stretches ahead), **Results**, **Experiments** (every unfinished one) and
**Finished** (last 48 h). The "Check" tile lists things that may be wrong, including holds overtaken by events.

Names come from `explain.json`, else the title of the thread that submitted the jobs, else the experiment's slug.

### What a job waits for

Worked out from the queue's own data (`waits.py`): `depends_on`, `approve_when`, `needs_approval`, `held_by_author`
and, for anything only a person knows, a describe-only field that approves and schedules nothing:

```bash
python3 organic/exp_queue.py edit 308-a 'waits_for={"not_before": "2026-12-26T00:00:00Z", "text": "the queue thread to release it"}'
```

Keys: `not_before`, `after_job` (ids), `text`. Once the date has passed or the named job has finished and the job is
still not approved, the page flags it. So does a hold note saying "wait for NNN" when experiment NNN has finished.

## How the forecast works

It replays the runners' rule: each runner is strictly serial and takes the first pending job in file order that
it accepts (`--only`, `approved`) whose dependencies are done and that no CPU lock blocks. A runner that finds
nothing eligible and no lock in the way exits, as the real one does, and a waiter chained on it starts then.

Job lengths, in order of preference: pace so far (eval rows, last three chunks per process); Kaggle eval sessions
from pairs per session and the median pairs/hour of past Kaggle sessions; the median of past jobs with the same
stage name (`box`, `libs-up`, ...); a `~N min` / `~N h` hint in the description; else 60% of the wall cap. Hover a
bar to see which. Kaggle results only arrive locally when a session finishes, so running Kaggle jobs show elapsed
time, not pairs.

## Safety

Read-only. It does not take `QUEUE.json.lock`, does not import `exp_queue.py` (frozen; see
`experiments/COORDINATION.md` §1), and only opens files for reading. `--dump` prints one JSON snapshot.

## On the phone (home Wi-Fi)

The server listens on all interfaces by default (`--host 0.0.0.0`), so any device on the home network can open
`http://<mac-name>.local:8765/` (or the Mac's LAN address, e.g. `http://192.168.1.20:8765/`). Requests from
outside private/link-local address ranges are refused. Everything is read-only from other devices: the only action
(starting Battlesphere) is accepted from this Mac alone, and Battlesphere button is hidden elsewhere. Use `--host 127.0.0.1`
to keep it on this Mac only. Start it detached so closing a Claude session doesn't stop it, e.g.
`organic/expq/start_detached.sh /tmp/queueviz.log -- nice -n 19 /usr/bin/python3 tools/queueviz/server.py`.

**Starts at login (since 2026-12-15):** launchd agent `~/Library/LaunchAgents/com.mtgrl.queueviz.plist`
(RunAtLoad + KeepAlive, nice 19, `--host 0.0.0.0`, log `/tmp/queueviz.log`). Restart after editing server.py:
`launchctl kickstart -k gui/$(id -u)/com.mtgrl.queueviz`. Remove: `launchctl bootout gui/$(id -u)/com.mtgrl.queueviz`
and delete the plist.

## Colab lane

Colab runs outside the queue, so the tracker reads a status file that the Colab monitor writes:
`organic/runs/colab/status.json` (override with `QUEUEVIZ_COLAB_STATUS=<path>`). No file = "not in use". The page
flags it **stale** if `updated_utc` is over 30 minutes old while the session isn't `stopped` or `idle`.

```json
{
  "updated_utc": "2026-12-15T13:10:00Z",
  "session": {"state": "running", "gpu": "A100 40GB", "started_utc": "2026-12-15T13:00:00Z"},
  "compute_units": {"start": 100, "used": 2.4, "remaining": 97.6, "rate_per_h": 11.8, "checked_utc": "..."},
  "last_sync_utc": "2026-12-15T13:08:00Z",
  "results_dir": "organic/runs/183-search-fit-triage/colab/",
  "notes": "optional one line",
  "jobs": [
    {"id": "183-sweep-w512", "exp": "183", "state": "running", "started_utc": "...", "eta_utc": "...",
     "finished_utc": null, "progress": 0.12, "progress_text": "epoch 3 of 25", "result": null, "description": "optional"}
  ]
}
```

`session.state`: running, idle, stopped or disconnected. Job `state`: queued, running, done or failed. `exp` is the
experiment number; times are UTC ISO-8601. Write the file atomically (write a temp file, then rename).
