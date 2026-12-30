#!/usr/bin/env python3
"""Bids for scarce compute: rank experiments by expected gain per hour, and explain adopt/drop decisions in numbers.

Everything is turned into one unit: points of match score for the finished bot (network + search), averaged over the
card sets by the weights in settings.json. Forecasts are first corrected by how such forecasts came out before
(record.tsv). This tool only ranks and explains. It never approves spending and never changes the queue.

  tools/bid new ID --kind network        write a bid to fill in (experiments/bids/ID.json)
  tools/bid rank                         who gets the hours, and why
  tools/bid show ID                      one bid's sums
  tools/bid decide ID --mh3 -0.3 0.5     what a result means: adopt, drop or test more
  tools/bid record EXP KIND 1.0 0.4      add a forecast and its result to the record
  tools/bid check                        find mistakes, bids of finished experiments, waiting jobs about a bot no longer in use,
                                         and scarce jobs in the queue that have no bid
  tools/bid refresh [--apply]            speeds and game counts from the training logs (on the Mac, or as the Mac last told)

A bid is needed for hours that run out or cost money (Kaggle GPU, Colab, Modal) and for a Mac job of more than 8 hours. Anything
else may have one, to say what comes first.

Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIDS = ROOT / "experiments/bids"
QUEUE = ROOT / "experiments/QUEUE.json"
KINDS = ("training", "network", "search", "lessons", "opening", "other")
STATUSES = ("open", "approved", "done", "withdrawn")
FINISHED = {"keep", "discard", "inconclusive", "diagnostic", "aborted", "crash", "done"}        # of an experiment
PULL = 1            # how many average past forecasts the overall record counts for, against a kind's own record
SPREAD = (0.3, 0.7)     # spread of a result around its corrected forecast: this many points, plus this share of the forecast
WORST, BEST = -5.0, 8.0     # one freak result must not set a kind's record
FIELDS = {"id", "title", "type", "status", "approved_by", "kind", "measured", "gain", "test_error", "follow_on",
          "hours", "run", "next_step", "speed", "chance_ok", "jobs", "why", "risk", "source", "crown"}


# ---------------------------------------------------------------- the record of past forecasts
def load_record(path=None):
    with (path or BIDS / "record.tsv").open(newline="") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    for row in rows:
        row["forecast"], row["observed"] = float(row["forecast"]), float(row["observed"])
    return rows


def spread(forecast):
    return SPREAD[0] + SPREAD[1] * abs(forecast)


def clip(x):
    return max(WORST, min(BEST, x))


def share_kept(record, kind):
    """The share of a forecast gain that came true, for this kind of idea, pulled toward the overall share."""
    points = [r for r in record if r["kind"] != "speed"]
    if not points:
        return 0.5
    mean = sum(r["forecast"] for r in points) / len(points)
    overall = sum(clip(r["observed"]) for r in points) / max(sum(r["forecast"] for r in points), 0.1)
    own = [r for r in points if r["kind"] == kind]
    return ((sum(clip(r["observed"]) for r in own) + PULL * overall * mean)
            / (sum(r["forecast"] for r in own) + PULL * mean))


def speed_kept(record):
    """The same for speed-ups, on a log scale."""
    own = [r for r in record if r["kind"] == "speed"]
    total = sum(math.log(r["forecast"]) for r in own)
    return sum(math.log(r["observed"]) for r in own) / total if total else 1.0


# ---------------------------------------------------------------- the sums
def below(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def upside(mean, sd):
    """Average gain when we keep a change only if it turned out positive."""
    if sd <= 1e-12:
        return max(0.0, mean)
    z = mean / sd
    return mean * below(z) + sd * math.exp(-z * z / 2) / math.sqrt(2 * math.pi)


def carry(settings, kind, measured):
    """How much of a gain without search is left with search."""
    return settings["carry"].get(kind, settings["carry"]["other"]) if measured == "raw" else 1.0


def prior(bid, settings, record):
    """Corrected gain and its spread for each set, in the points the test measures."""
    share = share_kept(record, bid["kind"])
    return {s: (share * bid["gain"].get(s, 0.0),
                spread(bid["gain"][s]) if bid["gain"].get(s) else 0.0) for s in settings["set_weights"]}


def training_gain(settings, run, hours, already=0.0):
    """Points from `hours` more of a standing training run that has had `already` hours of the plan."""
    r = settings["runs"][run]
    start = r["games_so_far"] + already * r["games_per_hour"]
    doublings = math.log2(1 + hours * r["games_per_hour"] / start)
    raw = sum(settings["set_weights"][s] * p for s, p in r["points_per_doubling"].items())
    return doublings * raw * settings["carry"]["training"]


def standing(settings, bids):
    """Hours of the standing run that are already promised, by approved bids."""
    run = settings["standing_run"]
    return sum(max(b["hours"][settings["runs"][run]["resource"]]) for b in bids
               if b["type"] == "training" and b["run"] == run and b["status"] == "approved")


def prices(settings, bids):
    """What one more hour is worth: the points it would bring if the standing run simply trained longer."""
    base = settings["runs"][settings["standing_run"]]
    hour = training_gain(settings, settings["standing_run"], 1.0, standing(settings, bids))
    out = {r: 0.0 for r in settings["resources"]}
    for name, res in settings["resources"].items():
        if res.get("games_per_hour"):
            out[name] = hour * res["games_per_hour"] / base["games_per_hour"]
        elif res.get("points_per_hour"):        # free hours that can't train: a small price, so that a long sweep must be worth something
            out[name] = res["points_per_hour"]
    return out


def cost(hours, price):
    return sum(price[r] * h for r, h in hours.items())


def fixed_cost(bid, settings):
    """What the hours cost on machines whose price is set by hand."""
    return sum(h[0] * settings["resources"][r].get("points_per_hour", 0.0) for r, h in bid["hours"].items())


def appraise(bid, settings, record, price, scale=1.0):
    """Value in points, chance that it pays, and the sums behind it. `scale` multiplies the bid's forecast."""
    if bid["type"] == "training":
        hours = bid["hours"][settings["runs"][bid["run"]]["resource"]][0]
        return {"value": scale * training_gain(settings, bid["run"], hours), "chance": 0.9, "sums": f"{hours:g} h more "
                "training at the measured rate of gain"}
    follow = cost(bid.get("follow_on", {}), price)
    ok = bid.get("chance_ok", 1.0)
    if bid["type"] == "speed":
        kept, saved, worth = speed_kept(record), 0.0, 0.0
        for r, f in bid["speed"].items():
            f = 1 + scale * (f ** (1.0 if bid.get("measured") == "yes" else kept) - 1)
            h = settings["resources"][r]["planned_hours"] * (1 - 1 / f)
            saved, worth = saved + h, worth + h * price[r]
        return {"value": max(0.0, ok * (worth - follow)), "chance": ok, "saved": saved,
                "sums": f"saves {saved:.1f} h over {settings['weeks']} weeks, {ok:.0%} chance it proves safe"}
    c, weights = carry(settings, bid["kind"], bid["measured"]), settings["set_weights"]
    scaled = dict(bid, gain={s: scale * g for s, g in bid["gain"].items()})
    p = prior(scaled, settings, record)
    mean = c * sum(weights[s] * m for s, (m, _) in p.items())
    sd = c * sum(weights[s] * d for s, (_, d) in p.items())
    noise = c * bid["test_error"] / 1.96
    seen = sd * sd / math.hypot(sd, noise) if sd else 0.0       # how far the test can move our opinion
    stated = sum(weights[s] * g for s, g in scaled["gain"].items())
    return {"value": ok * upside(mean - follow, seen), "chance": ok * below((mean - follow) / seen) if seen else 0.0,
            "mean": mean, "sums": f"forecast {stated:+.2f} on average over the sets, {mean:+.2f} after the record"
            + (" and search" if bid["measured"] == "raw" else "") + (f", {follow:.2f} for the follow-on run" if follow else "")}


def needed_scale(bid, settings, record, price, target):
    """How many times larger the forecast gain must be for the bid to be worth `target` points."""
    lo, hi = 1.0, 1.0
    while appraise(bid, settings, record, price, hi)["value"] < target:
        hi *= 2
        if hi > 64:
            return None
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if appraise(bid, settings, record, price, mid)["value"] < target else (lo, mid)
    return hi


def would_win(bid, a, scale):
    if bid["type"] == "speed":
        return f"wins if it saves about {a['saved'] * scale:.1f} h, not {a['saved']:.1f}"
    return f"wins if its forecast gain is {scale:.1f}x as large"


def choose(bids, values, settings, have):
    """The set of bids with the most value that fits, where hours nobody wins go to the standing run.

    Approved bids are always in. Fit is checked with each bid's largest hours, value with its likely hours.
    """
    run = settings["standing_run"]
    res = settings["runs"][run]["resource"]
    taken = [b for b in bids if b["status"] == "approved"]
    rest = sorted((b for b in bids if b["status"] == "open"), key=lambda b: -values[b["id"]])
    promised = standing(settings, bids)
    left = {r: have[r] - sum(max(b["hours"].get(r, [0])) for b in taken) for r in have}

    def filler(room):
        return training_gain(settings, run, max(0.0, room[res]), promised) if res in room else 0.0

    best = [-1.0, []]

    def walk(i, room, got, picked):
        if got + sum(values[b["id"]] for b in rest[i:]) + filler(room) <= best[0]:
            return
        if i == len(rest):
            best[0], best[1] = got + filler(room), picked
            return
        need = {r: max(h) for r, h in rest[i]["hours"].items()}
        if all(need[r] <= room.get(r, 0.0) + 1e-9 for r in need):
            walk(i + 1, {r: room[r] - need.get(r, 0.0) for r in room}, got + values[rest[i]["id"]], picked + [rest[i]])
        walk(i + 1, room, got, picked)

    walk(0, left, 0.0, [])
    spare = {r: left[r] - sum(max(b["hours"].get(r, [0])) for b in best[1]) for r in left}
    return best[1], spare


# ---------------------------------------------------------------- files
def load_settings():
    return json.loads((BIDS / "settings.json").read_text())


def problems(bid, settings):
    out = [f"unknown field {k}" for k in sorted(set(bid) - FIELDS)]
    for k in ("id", "title", "type", "status", "hours", "why", "source"):
        if not bid.get(k):
            out.append(f"{k} is missing")
    if out:
        return out
    if bid["status"] not in STATUSES:
        out.append(f"status must be one of {', '.join(STATUSES)}")
    if bid["status"] == "approved" and not bid.get("approved_by"):
        out.append("approved needs approved_by: who said yes, and when")
    known = settings["resources"]
    for r, h in bid["hours"].items():
        if r not in known:
            out.append(f"unknown resource {r}")
        elif not (isinstance(h, list) and len(h) == 2 and 0 < h[0] <= h[1]):
            out.append(f"hours for {r} must be [likely, at most]")
    out += [f"unknown resource {r}" for r in {**bid.get("follow_on", {}), **bid.get("speed", {})} if r not in known]
    if bid["type"] == "strength":
        if bid.get("kind") not in KINDS:
            out.append(f"kind must be one of {', '.join(KINDS)}")
        if bid.get("measured") not in ("raw", "search"):
            out.append("measured must be raw (no search) or search")
        if not isinstance(bid.get("test_error"), (int, float)) or bid["test_error"] <= 0:
            out.append("test_error must be the test's 95% half-width in points")
        if not bid.get("gain") or set(bid["gain"]) - set(settings["set_weights"]):
            out.append(f"gain needs points for: {', '.join(settings['set_weights'])}")
        elif max(map(abs, bid["gain"].values())) < 0.1 or max(map(abs, bid["gain"].values())) > 30:
            out.append("gain is in points: 0.515 is 1.5")
    elif bid["type"] == "speed":
        if not bid.get("speed") or min(bid["speed"].values(), default=0) <= 0:
            out.append("speed needs a factor for each resource, for example 1.1")
    elif bid["type"] == "training":
        if bid.get("run") not in settings["runs"]:
            out.append(f"run must be one of {', '.join(settings['runs'])}")
        elif settings["runs"][bid["run"]]["resource"] not in bid["hours"]:
            out.append(f"hours must include {settings['runs'][bid['run']]['resource']}")
    else:
        out.append("type must be strength, speed or training")
    if not 0 < bid.get("chance_ok", 1.0) <= 1:
        out.append("chance_ok must be between 0 and 1")
    return out


def load_bids(settings):
    bids, bad = [], []
    for path in sorted(BIDS.glob("*.json")):
        if path.name == "settings.json":
            continue
        try:
            bid = json.loads(path.read_text())
            found = problems(bid, settings)
            if bid.get("id") != path.stem:
                found.append("id must match the file name")
        except (ValueError, AttributeError, TypeError) as exc:
            found = [str(exc)]
        if found:
            bad.append((path.stem, found))
        else:
            bids.append(bid)
    return bids, bad


# ---------------------------------------------------------------- what people read
def fmt_hours(bid, settings):
    return ", ".join(f"{h[0]:g}" + (f" to {h[1]:g}" if h[1] > h[0] else "") + f" {settings['resources'][r]['unit']}"
                     for r, h in bid["hours"].items())


def rank_text(settings, record, bids, have):
    price = prices(settings, bids)
    live = [b for b in bids if b["status"] in ("open", "approved")]
    looks = {b["id"]: appraise(b, settings, record, price) for b in live}
    values = {i: a["value"] for i, a in looks.items()}
    won, spare = choose(live, {b["id"]: values[b["id"]] - fixed_cost(b, settings) for b in live}, settings, have)
    run = settings["runs"][settings["standing_run"]]
    res = run["resource"]

    def same(b):
        """What the bid's hours would bring in the standing run."""
        return cost({r: h[0] for r, h in b["hours"].items()}, price)

    def longest(b):
        """The machine a bid needs longest."""
        return max(b["hours"], key=lambda r: b["hours"][r][0])

    def per_hour(b):
        return values[b["id"]] / b["hours"][longest(b)][0]

    def edge(b):
        """Value above what its hours would bring in the standing run."""
        return values[b["id"]] - same(b)

    lines = [f"One more {settings['resources'][res]['name']} hour spent on {run['title']} brings about "
             f"**{price[res]:.3f} points**. A bid for those hours has to beat that.", "",
             "| Bid | Hours | Worth, points | The same hours of training, points | Chance it pays | Outcome |",
             "|---|---:|---:|---:|---:|---|"]
    order = sorted(live, key=lambda b: (b["status"] != "approved", b not in won, same(b) == 0,
                                         *((-edge(b), 0) if same(b) else (list(have).index(longest(b)), -per_hour(b)))))
    for b in order:
        if b["status"] == "approved":
            outcome = "approved" + (", though training longer would be worth more"
                                    if edge(b) < 0 and b["type"] != "training" else "")
        elif b in won:
            asks = any(settings["resources"][r]["ask_user"] for r in b["hours"])
            outcome = "**wins**, needs approval" if asks else f"free: in this order on the {settings['resources'][longest(b)]['name']}"
        elif not any(settings["resources"][r]["ask_user"] for r in b["hours"]):
            outcome = "loses: worth less than its hours" if values[b["id"]] < fixed_cost(b, settings) else "does not fit this week"
        else:
            outcome = "loses"
            too_big = [r for r, h in b["hours"].items() if h[1] > have.get(r, 0)]
            scale = None if too_big else needed_scale(b, settings, record, price, same(b))
            if too_big:
                outcome += f": needs more {settings['resources'][too_big[0]]['name']} than there is"
            elif scale and scale > 1.001:
                outcome += ": " + would_win(b, looks[b["id"]], scale)
        lines.append(f"| {b['title']} | {fmt_hours(b, settings)} | {values[b['id']]:.2f} | "
                     f"{'itself' if b['type'] == 'training' else format(same(b), '.2f') if same(b) else 'free'} | {looks[b['id']]['chance']:.0%} | {outcome} |")
    if spare.get(res, 0) > 0.05:
        extra = training_gain(settings, settings["standing_run"], spare[res], standing(settings, bids))
        lines += ["", f"Not taken: {spare[res]:.1f} {settings['resources'][res]['unit']}. Best use: {run['title']}, "
                  f"about {extra:.2f} points. Needs approval."]
    return "\n".join(lines)


def show_text(bid, settings, record, bids):
    price = prices(settings, bids)
    a = appraise(bid, settings, record, price)
    same = cost({r: h[0] for r, h in bid["hours"].items()}, price)
    out = [f"{bid['title']} ({bid['id']}, {bid['status']})", f"  why: {bid['why']}", f"  hours: {fmt_hours(bid, settings)}",
           f"  sums: {a['sums']}", f"  worth {a['value']:.3f} points; the same hours of training: {same:.3f}"]
    if bid.get("risk"):
        out.append(f"  risk: {bid['risk']}")
    if bid["type"] != "training" and a["value"] < same:
        scale = needed_scale(bid, settings, record, price, same)
        out.append("  " + (would_win(bid, a, scale) if scale else "no forecast size makes it win"))
    return "\n".join(out)


def decide_strength(bid, settings, record, bids, seen):
    """seen: {set: (gain, 95% half-width)} in the points the test measured. Returns the numbers behind the decision."""
    price = prices(settings, bids)
    p, c = prior(bid, settings, record), carry(settings, bid["kind"], bid["measured"])
    mean = var = 0.0
    for s, w in settings["set_weights"].items():
        m, d = p[s]
        if s in seen:
            d = d or 1.0        # a set the bid said nothing about: no gain expected, normal spread
            obs, se = seen[s][0], seen[s][1] / 1.96
            pull = d * d / (d * d + se * se)
            m, d = m + pull * (obs - m), d * math.sqrt(1 - pull)
        mean, var = mean + w * c * m, var + (w * c * d) ** 2
    sd = math.sqrt(var)
    follow = cost(bid.get("follow_on", {}), price)
    net = mean - follow
    return {"mean": mean, "lo": mean - 1.96 * sd, "hi": mean + 1.96 * sd, "cost": follow, "adopt": net > 0,
            "wrong": below(-net / sd) if net > 0 else below(net / sd),
            "regret": upside(-net, sd) if net > 0 else upside(net, sd)}


def decide_speed(settings, bids, factors, setup):
    """factors: {resource: (factor, low, high)}. Hours saved over the planning period, less the set-up hours."""
    price = prices(settings, bids)
    out = {"saved": [0.0] * 3, "points": 0.0, "setup": setup}
    for r, triple in factors.items():
        for i, f in enumerate(triple):
            h = settings["resources"][r]["planned_hours"] * (1 - 1 / f) - setup
            out["saved"][i] += h
            if i == 0:
                out["points"] += h * price[r]
    out["adopt"] = out["saved"][0] > 0
    return out


def decide_text(bid, settings, record, bids, args):
    lines = [bid["title"]]
    if args.speed:
        factors = {}
        for r, f, lo, hi in args.speed:
            if r not in settings["resources"]:
                raise ValueError(f"unknown resource {r}")
            factors[r] = (float(f), float(lo), float(hi))
        d = decide_speed(settings, bids, factors, args.setup)
        lines += [f"{'ADOPT' if d['adopt'] else 'DROP'}: saves {d['saved'][0]:.1f} h over {settings['weeks']} weeks "
                  f"({d['saved'][1]:.1f} to {d['saved'][2]:.1f}), after {d['setup']:g} h of set-up; worth about {d['points']:.2f} points",
                  "This counts hours only. It assumes the change does not alter what is learned; if it might, test strength too."]
    else:
        seen = {s: getattr(args, s) for s in settings["set_weights"] if getattr(args, s)}
        if not seen:
            raise ValueError("give a result: --mh3 GAIN ERROR, --fdn GAIN ERROR or --speed RESOURCE FACTOR LOW HIGH")
        d = decide_strength(bid, settings, record, bids, seen)
        lines += [f"{'ADOPT' if d['adopt'] else 'DROP'}: expected {d['mean']:+.2f} points for the finished bot "
                  f"({d['lo']:+.2f} to {d['hi']:+.2f}), against a cost of {d['cost']:.2f}",
                  f"Chance this is the wrong call: {d['wrong']:.0%}. Average loss from a wrong call: {d['regret']:.2f} points, "
                  "so more testing is worth at most that much."]
    if bid.get("crown"):
        lines.append("This is a match for a crown: its own pass rule decides, not this sum.")
    if bid.get("risk"):
        lines.append(f"Risk: {bid['risk']}")
    return "\n".join(lines)


def unbid_jobs(settings, bids, queue=None):
    """Waiting jobs on hours that run out or cost money, or of more than 8 hours on the Mac, which no bid names."""
    path = queue or QUEUE
    if not path.is_file():
        return None
    scarce = {j for r in settings["resources"].values() if r["ask_user"] for j in r.get("queue_names", [])}
    named = {j for b in bids for j in b.get("jobs", [])} | {b["id"][:3] for b in bids if b["status"] in ("open", "approved")}

    def needs(j):
        res = str(j.get("resource", "mac-cpu"))
        return res in scarce or scarce & set(j.get("uses") or []) or res in ("mac-cpu", "mac-gpu") and float(j.get("wall_cap_h") or 0) > 8

    return [j["id"] for j in json.loads(path.read_text())["jobs"]
            if j.get("status") == "pending" and needs(j) and j["id"] not in named and number_of(j) not in named]


def number_of(job):
    return (str(job.get("exp_id", "")).split("_") + [""])[1][:3]


def out_of_date(bids, root=None, queue=None):
    """Live bids of finished experiments, and waiting jobs about a bot that is no longer in use."""
    root = Path(root or ROOT)
    with (root / "experiments/INDEX.tsv").open(newline="") as fh:
        state = {number_of(r): r["status"] for r in csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)}
    out = []
    for b in bids:
        now = state.get(b["id"]) or state.get(b["id"][:3])
        if b["status"] in ("open", "approved") and now in FINISHED and not b.get("next_step"):
            out.append(f"bid {b['id']} is {b['status']}, but its experiment is {now}: set the bid to done, or say in next_step what the hours are still for")
    path = queue or root / "experiments/QUEUE.json"
    if path.is_file():
        bots = {v["bot"] for v in json.loads((root / "organic/bots/current.json").read_text()).values() if isinstance(v, dict) and v.get("bot")}
        data = json.loads(path.read_text())
        for j in data["jobs"]:
            bot = j.get("target_bot") or ((data.get("experiments") or {}).get(number_of(j)) or {}).get("bot")
            if bot and bot not in bots and j.get("status") == "pending":
                out.append(f"job {j['id']} waits and is about {bot}, which is no longer in use")
    return out


def worth_per_hour(resource):
    """Bid number -> points an hour on this resource, for live bids that want it."""
    settings, record = load_settings(), load_record()
    bids, _ = load_bids(settings)
    price = prices(settings, bids)
    return {b["id"]: appraise(b, settings, record, price)["value"] / b["hours"][resource][0] for b in bids
            if b["status"] in ("open", "approved") and resource in b["hours"]}


# ---------------------------------------------------------------- what the training logs say
def from_logs(root=None, since=339):
    """{results folder: {machine, games, hours, speed}} for training runs of experiment `since` or later. Runs under 15 minutes are
    left out: they are tests. A folder that a restart put aside (.part, .old) doesn't count."""
    out = {}
    for folder in sorted((Path(root or ROOT) / "organic/runs").glob("[0-9][0-9][0-9]*")):
        if int(folder.name[:3]) < since:
            continue
        for log in folder.glob("**/log.jsonl"):
            where = str(log.relative_to(folder))
            if ".part" in where or ".old" in where:
                continue
            try:
                lines = [ln for ln in log.read_text().splitlines() if ln.strip()]
                a, z = json.loads(lines[0]), json.loads(lines[-1])
                device = json.loads((log.parent / "config.json").read_text())["args"].get("train_device")
                games, hours = z["games"] - a["games"], z["wall_h"] - a["wall_h"]
            except (OSError, ValueError, KeyError, IndexError, TypeError):
                continue
            machine = "mac" if device == "mps" else "kaggle-gpu" if "/kaggle/" in f"/{where}" else "colab-l4" if "/colab/" in f"/{where}" else ""
            if hours < 0.25 or not machine:
                continue
            row = out.setdefault(folder.name, {"machine": machine, "games": 0, "hours": 0.0})
            row["games"], row["hours"] = row["games"] + z["games"], row["hours"] + hours
            row["speed"] = round((row.get("speed", 0) * (row["hours"] - hours) + games) / row["hours"])
    return {k: v | {"hours": round(v["hours"], 2)} for k, v in out.items()}


def refresh(settings, logs):
    """Puts speeds and game counts from the logs into `settings`; returns what changed, in words."""
    said = []
    for name, res in settings["resources"].items():
        runs = sorted(k for k, v in logs.items() if v["machine"] == name and int(k[:3]) >= int(res.get("speed_from", "0")[:3]))
        if runs and res.get("games_per_hour") and res["games_per_hour"] != logs[runs[-1]]["speed"]:
            said.append(f"{name}: {res['games_per_hour']:,} -> {logs[runs[-1]]['speed']:,} games an hour ({runs[-1]})")
            res["games_per_hour"], res["speed_from"] = logs[runs[-1]]["speed"], runs[-1][:3]
    for name, run in settings["runs"].items():
        res = settings["resources"][run["resource"]]
        run["games_per_hour"] = res["games_per_hour"]
        for folder in run.get("chain", {}):
            if folder in logs:
                run["chain"][folder] = logs[folder]["games"]
        total = run["games_before"] + sum(n or 0 for n in run["chain"].values()) if "chain" in run else run["games_so_far"]
        if total != run["games_so_far"]:
            said.append(f"{name}: {run['games_so_far']:,} -> {total:,} games so far")
            run["games_so_far"] = total
    return said


def logs_of_mac():
    """The Mac's own logs, or in a cloud clone what the Mac last told about them."""
    if QUEUE.is_file():
        return from_logs()
    import queue_client
    return queue_client.board(ROOT, queue_client.remote_of(ROOT)).get("speeds") or {}


def template(bid_id, kind):
    bid = {"id": bid_id, "title": "", "type": "strength", "status": "open", "kind": kind, "measured": "raw",
           "gain": {"mh3": 0.0, "fdn": 0.0}, "test_error": 0.5, "follow_on": {}, "hours": {"kaggle-gpu": [1.0, 1.5]},
           "chance_ok": 1.0, "jobs": [], "why": "", "risk": "", "source": ""}
    if kind == "speed":
        for k in ("kind", "measured", "gain", "test_error"):
            del bid[k]
        bid.update(type="speed", speed={"kaggle-gpu": 1.1})
    return bid


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new")
    s.add_argument("id")
    s.add_argument("--kind", choices=KINDS + ("speed",), required=True)
    s = sub.add_parser("rank")
    s.add_argument("--have", action="append", default=[], metavar="RESOURCE=HOURS")
    s = sub.add_parser("show")
    s.add_argument("id")
    s = sub.add_parser("decide")
    s.add_argument("id")
    s.add_argument("--mh3", nargs=2, type=float, metavar=("GAIN", "ERROR"))
    s.add_argument("--fdn", nargs=2, type=float, metavar=("GAIN", "ERROR"))
    s.add_argument("--speed", nargs=4, action="append", metavar=("RESOURCE", "FACTOR", "LOW", "HIGH"))
    s.add_argument("--setup", type=float, default=0.0, help="hours lost to set-up over the period")
    s = sub.add_parser("record")
    s.add_argument("exp")
    s.add_argument("kind", choices=KINDS + ("speed",))
    s.add_argument("forecast", type=float)
    s.add_argument("observed", type=float)
    s.add_argument("--note", default="")
    sub.add_parser("check")
    s = sub.add_parser("refresh")
    s.add_argument("--apply", action="store_true", help="write settings.json")
    args = ap.parse_args(argv)

    if args.cmd == "new":
        path = BIDS / f"{args.id}.json"
        try:
            with path.open("x") as stream:
                stream.write(json.dumps(template(args.id, args.kind), indent=1) + "\n")
        except FileExistsError:
            print(f"{path} exists", file=sys.stderr)
            return 2
        print(f"fill in {path}, then: tools/bid show {args.id}")
        return 0
    if args.cmd == "record":
        if args.kind == "speed" and min(args.forecast, args.observed) <= 0:
            print("a speed is a factor above 0, for example 1.1", file=sys.stderr)
            return 2
        if args.kind != "speed" and args.forecast < 0:
            print("give the forecast as a gain: the change's score minus 50", file=sys.stderr)
            return 2
        if any(r["exp"] == args.exp and r["kind"] == args.kind and r["note"] == args.note for r in load_record()):
            print(f"{args.exp} is already in the record", file=sys.stderr)
            return 2
        with (BIDS / "record.tsv").open("a") as stream:
            stream.write(f"{args.exp}\t{args.kind}\t{args.forecast:g}\t{args.observed:g}\t{' '.join(args.note.split())}\n")
        return 0

    settings, record = load_settings(), load_record()
    if args.cmd == "refresh":
        said = refresh(settings, logs_of_mac())
        print("\n".join(said) or "settings.json agrees with the logs")
        if args.apply and said:
            (BIDS / "settings.json").write_text(json.dumps(settings, indent=1) + "\n")
        return 0
    bids, bad = load_bids(settings)
    for name, found in bad:
        print(f"{name}: {'; '.join(found)}", file=sys.stderr)
    if args.cmd == "check":
        missing = unbid_jobs(settings, bids)
        if missing is None:
            print("no QUEUE.json here: the queue was not checked")
        elif missing:
            print("scarce jobs without a bid: " + ", ".join(missing))
        old = out_of_date(bids)
        print("".join(x + "\n" for x in old), end="")
        print(f"{len(bids)} good bids, {len(bad)} with mistakes")
        return 1 if bad or missing or old else 0
    if args.cmd == "rank":
        have = {r: v["hours_now"] for r, v in settings["resources"].items()}
        for item in args.have:
            r, _, h = item.partition("=")
            if r not in have:
                print(f"unknown resource {r}", file=sys.stderr)
                return 2
            have[r] = float(h)
        print(rank_text(settings, record, bids, have))
        return 1 if bad else 0
    bid = next((b for b in bids if b["id"] == args.id), None)
    if bid is None:
        print(f"no usable bid {args.id}", file=sys.stderr)
        return 2
    try:
        print(show_text(bid, settings, record, bids) if args.cmd == "show"
              else decide_text(bid, settings, record, bids, args))
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
