"""Approval by experiment instead of job by job, and jobs aimed at a bot that is no longer in use.

QUEUE.json holds `experiments`, set only on the Mac, after explicit approval (exp_queue.py budget):

  "experiments": {"319": {"kaggle-cpu": 380, "mac": 0, "bot": "c1", "by": "approver, 27 Dec", "utc": "..."}}

A waiting job of 319 is approved by itself while the hours its experiment has used and promised stay within the budget of its
pool. A pool the budget doesn't name works as before, and 0 keeps an experiment off a machine. Colab and Modal are money:
each such job still needs its own yes, whatever the budget says.

A job may name the bot it is about (`target_bot`, or `bot` in the budget). Once organic/bots/current.json no longer has that
bot, its waiting jobs are held, once, and one message says which. Running jobs are left alone.
"""
from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path
from typing import Any

from . import planner, writeup
from .store import utc_now

POOLS = ("mac", "kaggle-cpu", "kaggle-gpu")
BOTS = "organic/bots/current.json"
OVER = "over its experiment's budget"


def pool(job: dict) -> str | None:
    res = planner.job_resource(job)
    return res if res in POOLS else "mac" if res in planner.MAC_FAMILY | planner.SIDE else None


def hours(job: dict) -> float:
    """What the job used if it has ended, what it may use otherwise, and its earlier runs. Kaggle: session hours, always as booked."""
    k = job.get("kaggle") or {}
    try:
        before = float(job.get("hours_before") or 0)
        if job.get("status") in ("skipped", "disabled"):
            return before
        if pool(job) != "mac":
            return before + max(1, int(k.get("shards", 1))) * float(k.get("hours") or job["wall_cap_h"])
        if job.get("status") in ("done", "failed"):
            return before + float(job.get("wall_s") or 0) / 3600
        return before + float(job["wall_cap_h"])
    except (KeyError, TypeError, ValueError):
        return math.inf          # no time limit: no budget can cover it


def of(data: dict, job: dict) -> dict:
    return (data.get("experiments") or {}).get(writeup.number(str(job.get("exp_id", "")))) or {}


def spent(data: dict, archived: list[dict], num: str, name: str, but: str = "") -> float:
    """Hours of this pool the experiment has used or promised: ended, running and approved jobs, without job `but`."""
    live = {j["id"] for j in data["jobs"]}
    return sum(float(j.get("hours_before") or 0) if j.get("status", "pending") == "pending" and not j.get("approved") else hours(j)
               for j in [*data["jobs"], *(a for a in archived if a["id"] not in live)]
               if j["id"] != but and writeup.number(str(j.get("exp_id", ""))) == num and pool(j) == name)


def over(data: dict, archived: list[dict], job: dict) -> str | None:
    """Why the budget doesn't cover this job, or None: it does, or there is no budget for its pool."""
    name = pool(job)
    cap = of(data, job).get(name) if name else None
    if cap is None:
        return None
    had, needs = spent(data, archived, writeup.number(job["exp_id"]), name, but=job["id"]), hours(job)
    return None if had + needs <= cap + 1e-9 else f"{OVER}: {cap:g} h of {name}, {had:g} used or promised, and this job may take {needs:g}"


def waits_on_budget(job: dict) -> bool:
    """Not approved, and for no reason that is its own: nobody held it, and it spends no money."""
    reasons = job.get("needs_approval") or []
    return (job.get("status", "pending") == "pending" and not job.get("approved")
            and not any(job.get(k) for k in ("uses", "held_by_author", "held_by_hand", "approve_when", "approval_void", "held_for_bot", "kill_requested"))
            and not any(r.startswith("the memory guard") or "has no bid" in r for r in reasons))


def cover(data: dict, archived: list[dict]) -> list[str]:
    """Approves, in queue order, what the budgets cover. Changes `data`; returns the ids."""
    out = []
    for j in data["jobs"]:
        b = of(data, j)
        if b.get(pool(j) or "") and waits_on_budget(j) and over(data, archived, j) is None:
            j["approved"], j["approved_note"] = True, f"{utc_now()}: within its experiment's budget ({b.get('by', '')})"
            no_longer_over(j)               # its other reasons stay: the memory guard and `retry` ask whether it costs something
            out.append(j["id"])
    return out


def no_longer_over(job: dict) -> None:
    left = [r for r in job.pop("needs_approval", None) or [] if not r.startswith(OVER)]
    if left:
        job["needs_approval"] = left


def release(data: dict, archived: list[dict], job_id: str) -> str:
    """The author gives a held job free. It runs only if nothing else stands in its way. Changes `data`."""
    j = next(x for x in data["jobs"] if x["id"] == job_id)
    if j.get("status", "pending") != "pending" or not j.get("held_by_author") or any(j.get(k) for k in ("held_by_hand", "held_for_bot", "approve_when", "approval_void")):
        return f"{job_id} can only be approved on the Mac"
    j.pop("held_by_author", None)
    no_longer_over(j)
    why = over(data, archived, j)
    if why:
        j["needs_approval"] = [*(j.get("needs_approval") or []), why]
    if j.get("needs_approval"):
        return f"{job_id} is no longer held by its author, but still waits: {'; '.join(j['needs_approval'])}"
    j["approved"] = True
    return f"released {job_id}"


def bots_now(root: Path) -> set[str]:
    """The bots in use, or an empty set if the file can't be read: then nothing is held."""
    try:
        d = json.loads((Path(root) / BOTS).read_text())
        return {v["bot"] for v in d.values() if isinstance(v, dict) and v.get("bot")}
    except (OSError, ValueError, KeyError):
        return set()


def hold_retired(data: dict, bots: set[str]) -> list[tuple[str, str]]:
    """Holds waiting jobs about a bot that is no longer in use. Only once for each job: an approval given after that stands. A bot
    this queue has never seen in use (a wrong name, or one crowned in a commit the Mac hasn't got) holds nothing.
    Changes `data`; returns (job, bot)."""
    out, seen = [], set(data.get("bots_seen") or [])
    if bots - seen:
        data["bots_seen"] = sorted(seen | bots)
    for j in data["jobs"] if bots else ():
        bot = j.get("target_bot") or of(data, j).get("bot")
        if bot not in seen or bot in bots or j.get("status", "pending") != "pending" or j.get("held_for_bot") == bot:
            continue
        j["held_for_bot"], j["approved"] = bot, False
        j.pop("approve_when", None)
        j.pop("held_by_author", None)
        j["needs_approval"] = [*(j.get("needs_approval") or []), f"it is about {bot}, which is no longer in use"]
        out.append((j["id"], bot))
    return out


def retired_text(held: list[tuple[str, str]], data: dict, bots: set[str]) -> str:
    by = {j["id"]: writeup.number(str(j.get("exp_id", ""))) for j in data["jobs"]}
    exps = sorted({by[i] for i, _ in held})
    return (f"{len(held)} waiting jobs of {len(exps)} experiments ({', '.join(exps)}) are about {', '.join(sorted({b for _, b in held}))}, which "
            f"is no longer in use (now: {', '.join(sorted(bots))}). They are held, not closed: approve them as they are, or send new ones for the new bot")


def bids_module(root: Path) -> Any:
    """tools/bids.py of this checkout."""
    spec = importlib.util.spec_from_file_location("bids", Path(root) / "tools/bids.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def bid_worth(root: Path) -> dict[str, float]:
    """Experiment number -> points per GPU hour of its bid."""
    worth = bids_module(root).worth_per_hour("kaggle-gpu")
    out: dict[str, float] = {}
    for name, w in worth.items():           # "308c" is a bid of 308
        out[name[:3]] = max(w, out.get(name[:3], 0.0))
    return out


def place_before(jobs: list[dict], new: dict, worth: dict[str, float]) -> str | None:
    """The first waiting GPU job of another experiment whose bid is worth less an hour: a new one goes before it."""
    mine = worth.get(writeup.number(new["exp_id"]))
    if planner.job_resource(new) != "kaggle-gpu" or mine is None:
        return None
    return next((j["id"] for j in jobs if planner.job_resource(j) == "kaggle-gpu" and j.get("status", "pending") == "pending"
                 and j.get("exp_id") != new["exp_id"] and worth.get(writeup.number(str(j.get("exp_id", ""))), 0.0) < mine), None)


def set_budget(data: dict, num: str, changes: dict[str, Any], by: str) -> dict:
    exps = data.setdefault("experiments", {})
    b = exps.get(num, {}) | changes
    b = {k: v for k, v in b.items() if v is not None} | {"by": by, "utc": utc_now()}
    exps[num] = b
    return b


def lines(data: dict, archived: list[dict]) -> list[str]:
    out = []
    for num, b in sorted((data.get("experiments") or {}).items()):
        caps = ", ".join(f"{p} {spent(data, archived, num, p):.1f} of {b[p]:g} h" for p in POOLS if p in b)
        out.append(f"{num}: {caps or 'no hours'}" + (f"; about {b['bot']}" if b.get("bot") else "") + f"; approved by {b.get('by', '?')}")
    return out or ["no experiment has a budget"]
