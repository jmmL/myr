"""Experiment 294: compare the frozen human model with the frozen a8 network.

The replay probe compares only observed human choices on the same approximate
menus, holding out the identical whole drafts used by experiment 283. The
Dirac fork probe is independent: a8 itself chooses on complete legal menus and
both candidate actions are played out with the same continuation policy.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from human_pretrain import Cards, Encoder, KINDS, KEY, batches, draft_hash, game_key, replay_rows
from human_full import GAME_FIELDS, TURN_FIELDS

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "organic/runs/294-human-vs-a8"
HUMAN = ROOT / "organic/runs/283-human-play/pretrained"
DATA = HUMAN.parent / "data"
A7 = ROOT / "organic/runs/170-retrain-corrected/pick/final.pt"
M2 = ROOT / "organic/runs/234-mh3-adaptation/M2/final.pt"
ACTIONS = dict(enumerate("pass land cast activate attack block done target mode choose keep mulligan".split()))


def sample_games(folder, count, seed):
    eligible = []
    for row in batches(folder / "replay_games.parquet", GAME_FIELDS):
        if any(row[k] is None for k in (*KEY, "on_play", "won", "num_mulligans", "opp_num_mulligans")):
            continue
        if draft_hash(row["draft_id"]) % 100:
            continue
        key = game_key(row)
        order = hashlib.blake2b(repr((seed, key)).encode(), digest_size=16).digest()
        eligible.append((order, key, row))
    selected = {}
    for _, key, row in sorted(eligible, key=lambda item: item[0]):
        selected.setdefault(key, row)
        if len(selected) == count:
            break
    return selected


def read_replays(folder, selected):
    drafts = {key[0] for key in selected}
    hands, turns = defaultdict(list), defaultdict(list)
    for row in batches(folder / "replay_hands.parquet", list(KEY) + ["candidate", "hand"], drafts):
        key = game_key(row)
        if key in selected and row["candidate"] is not None:
            hands[key].append(row)
    for row in batches(folder / "replay_turns.parquet", TURN_FIELDS, drafts):
        key = game_key(row)
        if key in selected and row["side"] in ("user", "oppo") and row["turn"] is not None:
            turns[key].append(row)
    return hands, turns


def tensor_batch(rows):
    import torch
    from torch.nn.utils.rnn import pad_sequence

    out = {}
    for key in ("tok_f", "tok_i", "glo_f", "glo_i", "opt_f", "opt_i", "ntok", "nopt"):
        values = [torch.as_tensor(row[key]) for row in rows]
        if key.startswith(("tok_", "opt_")):
            values = pad_sequence(values, batch_first=True)
        else:
            values = torch.stack(values)
        out[key] = values.float() if key.endswith("_f") else values.long()
    return out


def estimate(groups):
    """Ratio-of-sums, draft/game-clustered standard error."""
    a = np.asarray(list(groups.values()), dtype=float)
    n = int(a[:, 0].sum())
    x = a[:, 1:].sum(axis=0) / n
    residual = a[:, 1:] - a[:, :1] * x
    se = np.sqrt((residual ** 2).sum(axis=0) * len(a) / max(len(a) - 1, 1)) / n
    return n, len(a), x.tolist(), (1.96 * se).tolist(), (3.5 * se).tolist()


def situation(row):
    turn = round(float(row["glo_f"][0]) * 20)
    life = row["glo_f"][13:15] * 20
    k = KINDS[row["kind"]]
    phase = "opening" if turn == 0 else "early" if turn <= 6 else "middle" if turn <= 12 else "late"
    lead = "behind" if life[0] < life[1] - 3 else "ahead" if life[0] > life[1] + 3 else "close"
    return [k, f"{k}/{phase}", f"{k}/{lead}"]


def example(row, names, choices, targets, probs, key):
    def card(i):
        return names[i - 1] if 0 < i <= len(names) else "unknown"

    def describe(j):
        a, source, target = row["opt_i"][j, :3]
        def obj(pointer):
            if pointer == 0:
                return None
            if pointer <= 2:
                return "self" if pointer == 1 else "opponent"
            return card(row["tok_i"][pointer - 1, 0])
        return {"action": ACTIONS.get(int(a), str(a)), "source": obj(source), "target": obj(target)}

    return {"game": list(key), "individual_player_turn": round(float(row["glo_f"][0]) * 20),
            "life": [round(float(x) * 20) for x in row["glo_f"][13:15]],
            "hand": [card(i) for i, zone, seat, *_ in row["tok_i"] if zone == 1 and seat == 0],
            "battlefield": [[card(i) for i, zone, seat, *_ in row["tok_i"] if zone == 2 and seat == p] for p in (0, 1)],
            "human_record": [describe(j) for j in targets], "human_model": describe(choices[0]),
            "a7_network": describe(choices[1]), "target_probability": probs}


def agreement(count, seed):
    import torch
    import cores
    from model import Model, ModelConfig, load

    cores.setup()
    meta = torch.load(HUMAN.parent / "pilot2-shards/cards_meta.pt", map_location="cpu", weights_only=False)
    spec, tables = meta["spec"], meta["tables"]
    names = spec["names"]
    # Same zero-padding as pad_217.py; the omitted player counters are all
    # zero in reconstructed replays. Keep the original a7 weights otherwise.
    ck = torch.load(A7, map_location="cpu", weights_only=False)
    state = ck["state"]
    weight = state["cards.ids.weight"]
    assert len(names) == 941 and len(weight) == 311
    state["cards.ids.weight"] = torch.cat((weight, weight.new_zeros(len(names) + 1 - len(weight), weight.shape[1])))
    a7 = Model(spec, tables, ModelConfig(**{**ck["cfg"], "plctr": True}))
    a7.load_state_dict(state)
    models = [load(HUMAN / "final.pt", spec, tables).eval(), a7.eval(), load(M2, spec, tables).eval()]
    cards = Cards(DATA / "cards.parquet", names)
    all_results = {}
    for expansion in ("FDN", "MH3"):
        folder = DATA / expansion
        selected = sample_games(folder, count, seed)
        hands, turns = read_replays(folder, selected)
        enc = Encoder(cards)
        strata = defaultdict(lambda: defaultdict(lambda: np.zeros(5)))
        examples = defaultdict(list)
        pending = []
        def score():
            if not pending:
                return
            rows, keys = zip(*pending)
            features = tensor_batch(rows)
            with torch.inference_mode():
                outputs = [model(features) for model in models]
                probs = [logits.softmax(-1).numpy() for logits, _ in outputs]
                picks = [p.argmax(-1) for p in probs]
            for i, (r, key) in enumerate(pending):
                target = np.flatnonzero(r["target"] > 0)
                h, a, m = [int(pred[i] in target) for pred in picks]
                for s in situation(r):
                    strata[s][key[0]] += [1, h, a, m, h - a]
                if h and not a:
                    kind = KINDS[r["kind"]]
                    p = [float(v[i, target].sum()) for v in probs]
                    ex = example(r, names, [x[i] for x in picks], target, p, key)
                    examples[kind].append((p[0] - p[1], ex))
                    examples[kind].sort(key=lambda x: -x[0])
                    del examples[kind][8:]
            pending.clear()
        malformed = 0
        for key, meta in selected.items():
            try:
                for row in replay_rows(meta, turns.get(key, []), hands.get(key, []), enc):
                    if row is not None and row["weight"] > 0 and row["nopt"] >= 2:
                        pending.append((row, key))
            except (ValueError, TypeError, OverflowError):
                malformed += 1
            if len(pending) >= 256:
                score()
        score()
        stats = {}
        for kind, group in sorted(strata.items()):
            n, clusters, rates, ci, adj = estimate(group)
            stats[kind] = dict(rows=n, drafts=clusters, human=rates[0], a7=rates[1], m2=rates[2],
                               delta=rates[3], ci95=ci[3], simultaneous_halfwidth=adj[3])
        all_results[expansion] = {"games": len(selected), "drafts": len({k[0] for k in selected}), "malformed": malformed,
                                  "rows_by_situation": stats, "examples": {k: [x[1] for x in v] for k, v in examples.items()}}
        (OUT / "agreement.json").write_text(json.dumps(all_results, indent=2, default=int))
        print(json.dumps({"expansion": expansion, "games": len(selected), "overall": {k: v for k, v in stats.items() if "/" not in k}}), flush=True)


# The engine builds one card table per matchup from both decks and every imagined opponent deck, and refuses it when it
# holds a card pair whose rules interaction is unverified. MH3's full closed list holds three such combinations
# (stackkwgrant, copyexceptrebase, energykickmana), so every searched MH3 game was refused. The imagined opponents
# therefore leave out the decks with these four cards (561 of 6,625). The list is fixed for all games, so it tells the
# searcher nothing about the real opponent. Real pairs that hold a refused combination are still skipped (about 1 in 6).
MH3_BELIEF_DROP = {"Party Thrasher", "Archway of Innovation", "Cursed Mirror", "Reiterating Bolt"}
MIN_GAMES = 30  # the preregistered minimum for any claim


def mh3_belief(pool):
    out = OUT / "mh3-belief"
    out.mkdir(parents=True, exist_ok=True)
    lines = pool.read_text().splitlines()
    keep = [lines[0]]
    for line in lines[1:]:
        name, split = line.split("\t")[:2]
        if split != "train":
            continue
        cards = json.loads((pool.parent / "decks" / f"{name}.json").read_text())["cards"]
        if not MH3_BELIEF_DROP & {c["name"] for c in cards}:
            keep.append(line)
    (out / "pool.tsv").write_text("\n".join(keep) + "\n")
    if not (out / "decks").exists():
        (out / "decks").symlink_to(pool.parent / "decks")
    print(f"MH3 imagined opponents: {len(keep) - 1} decks", flush=True)
    return out / "pool.tsv"


SEEDS = {"FDN": 29402, "MH3": 29403}
GAMES = 64
SAVED_FDN = 25  # deals 0-24 were saved by the second attempt (22 Dec); 25 is its unfinished 47-turn game


def native_config(f, expansion):
    if expansion == "MH3":
        f.POOL_TSV = ROOT / "draft-zero/data/gorge-mh3/pool.tsv"
        f.BELIEF = 6625
    source = OUT / ("a7-fdn.orgw" if expansion == "FDN" else "a7-joint.orgw")
    human = HUMAN / ("fdn.orgw" if expansion == "FDN" else "final.orgw")
    config = f.a8_vs_a8(128, 2)
    config.update(go_net=[str(human), str(source)], plctr=True,
                  set="fdn" if expansion == "FDN" else "fdnblbmh3", playout=0,
                  playout_look_tau=[0.0, 0.03], open_rule=["", f.OR], bottom_rule=["", f.BR])
    if expansion == "MH3":
        config["opp_belief_pool"] = str(mh3_belief(f.POOL_TSV))
    return config


def native(expansion, games, hours, seed, cores):
    import fork_268 as f

    parallel = max(1, cores // 2)
    config = native_config(f, expansion)
    # The native comparison uses the real a8 search, with the human raw policy
    # on the same public information. Finish both choices by a7 raw, including
    # identical position-keyed luck. These are diagnostics, not equal-time gates.
    a = SimpleNamespace(out=str(OUT / "forks"), p=0.20, reps=6, kinds="", no_control=False,
                        finish="raw", cand="", seed=seed, games=games, chunk=parallel,
                        parallel=parallel, hours=hours, split="eval")
    played = f.run_arm(a, expansion, config)["games"]
    print(f"{expansion}: {played} of {games} source games played", flush=True)
    if played < min(games, MIN_GAMES):  # refused matchups are skipped silently by the engine
        raise SystemExit(f"{expansion}: only {played} games, under the preregistered {MIN_GAMES}")


def one_deal(expansion, deal):
    """Play one of the 64 preregistered deals with native()'s settings, in a chunk of its own."""
    import time
    import fork_268 as f
    from rollout import paired_deals

    f.check_lib()
    config = native_config(f, expansion)
    decks = f.split_decks("eval")
    deals = paired_deals(GAMES, len(decks), SEEDS[expansion], None)[::2]
    folder = OUT / "forks" / expansion
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / f"c{deal:06d}.jsonl"
    log.unlink(missing_ok=True)
    config.update(fork_p=0.20, fork_reps=6, fork_kinds=[], fork_no_control=False, fork_log=str(log))
    t0, c0 = time.time(), f.cpu()
    n, st = f.play_chunk(decks, deals[deal:deal + 1], config, games=1)
    refused = st.get("BadDeals", 0)
    if n + refused != 1:
        raise SystemExit(f"{expansion} deal {deal}: {n} games ended and {refused} refused, expected one in all")
    if not log.exists():
        log.write_text("")
    log.with_suffix(".done").write_text(json.dumps({"chunk": deal, "games": n, "refused": refused,
                                                    "wall_s": round(time.time() - t0, 1), "cpu_s": round(f.cpu() - c0, 1),
                                                    "fork_diff": st.get("ForkDiff", 0), "panics": st.get("Panics", 0)}))


def run_deals(shard, shards, hours, cores):
    """One shard of the deals without a saved game. Every deal has its own process, so a very long game holds up only
    itself; no deal starts after `hours`, and one still running at the session's end stays unfinished."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import subprocess
    import sys
    import time

    todo = {"FDN": list(range(SAVED_FDN, GAMES)), "MH3": list(range(GAMES))}
    tasks = [(e, d) for i in range(GAMES) for e in ("FDN", "MH3") for d in todo[e][i:i + 1]][shard::shards]
    t0 = time.time()

    def play(task):
        expansion, deal = task
        if time.time() - t0 > hours * 3600:
            return f"NOT STARTED {expansion} {deal}"
        r = subprocess.run([sys.executable, __file__, "deal", "--expansion", expansion, "--deal", str(deal)])
        done = OUT / "forks" / expansion / f"c{deal:06d}.done"
        return f"{expansion} {deal} rc={r.returncode} {done.read_text() if done.exists() else 'UNFINISHED'}"

    bad = 0
    with ThreadPoolExecutor(max(1, cores // 2)) as pool:
        for k, job in enumerate(as_completed([pool.submit(play, t) for t in tasks]), 1):
            line = job.result()
            bad += "UNFINISHED" in line
            print(f"PROGRESS {k}/{len(tasks)} wall_h={(time.time() - t0) / 3600:.2f} {line}", flush=True)
    if bad:
        raise SystemExit(f"{bad} deals failed")


def summarize():
    result = {"agreement": json.loads((OUT / "agreement.json").read_text()), "native": {}}
    kind_names = {1: "priority", 2: "attack", 3: "block", 4: "target", 5: "mode", 6: "choose", 8: "mulligan"}
    search_categories = {0: "land", 1: "combat", 2: "cast", 3: "other"}
    action_pairs = {frozenset(p) for p in [("pass", "cast"), ("land", "cast"), ("land", "pass"),
                                          ("attack", "done"), ("block", "done"), ("keep", "mulligan")]}
    for expansion in ("FDN", "MH3"):
        folder = OUT / "forks" / expansion
        groups = defaultdict(lambda: defaultdict(lambda: np.zeros(4)))
        cases, total_games, failures = [], 0, 0
        for path in sorted(folder.glob("c*.jsonl")):
            if not path.with_suffix(".done").exists():
                continue
            records = [json.loads(line) for line in path.read_text().splitlines()]
            total_games += sum(bool(r.get("end")) for r in records)
            for r in records:
                if r.get("end"):
                    continue
                failures += r.get("fin_panic", 0)
                if r.get("fin_panic"):
                    continue
                fin = r.get("fin", {})
                def gains(move):
                    if move == r["src"]:
                        return np.zeros(6)
                    return np.asarray(fin[str(move)]) - np.asarray(fin[str(r["src"])])
                diff = gains(r["cand"])
                control = gains(r["ctrl"])
                key = (path.name, r["game"])
                kind = kind_names.get(r["dkind"], str(r["dkind"]))
                if r["dkind"] == 1 and r["po_kind"] >= 0:
                    kind += "/" + search_categories[r["po_kind"]]
                turn = "early" if r["turn"] <= 6 else "middle" if r["turn"] <= 12 else "late"
                labels = ["all", kind, f"{kind}/{turn}"]
                if r["cand"] != r["src"] and "context" in r:
                    context = r["context"]
                    a = ACTIONS.get(context["a8"]["kind"])
                    h = ACTIONS.get(context["human"]["kind"])
                    if frozenset((h, a)) in action_pairs:
                        labels.append(f"disagreement/human {h}/a8 {a}")
                for label in labels:
                    groups[label][key] += [1, diff.mean(), control.mean(), r["cand"] != r["src"]]
                if r["cand"] != r["src"] and diff.mean() > 0 and "context" in r:
                    cases.append({"game": key, "turn": r["turn"], "kind": kind, "context": r["context"],
                                  "a8_results": fin[str(r["src"])], "human_results": fin[str(r["cand"])],
                                  "paired_gain": float(diff.mean())})
        stats = {}
        for label, group in groups.items():
            n, g, x, ci, adj = estimate(group)
            stats[label] = {"decisions": n, "games": g, "gain": x[0], "ci95": ci[0],
                            "simultaneous_halfwidth": adj[0], "control": x[1], "control_ci95": ci[1],
                            "disagreement_rate": x[2]}
        # Preserve every positive fork for audit; examples are exploratory,
        # and a positive individual fork can be luck despite paired seeds.
        cases.sort(key=lambda case: -case["paired_gain"])
        result["native"][expansion] = {"source_games": total_games, "finish_panics": failures,
                                       "situations": stats, "positive_cases": cases}
    (OUT / "summary.json").write_text(json.dumps(result, indent=2, default=int))


def collect():
    paths = list((OUT / "kaggle").glob("*/out/organic/runs/294-human-vs-a8/agreement.json"))
    complete = [json.loads(path.read_text()) for path in paths]
    complete = [r for r in complete if set(r) == {"FDN", "MH3"}]
    if len(complete) != 1:
        raise RuntimeError("Expected one complete remote agreement artifact")
    (OUT / "agreement.json").write_text(json.dumps(complete[0], indent=2))


def collect_native():
    """Merge every attempt's finished games, one file per deal. A game counts only if its end was logged."""
    import shutil

    roots = sorted((OUT / "kaggle-native").glob("*/out/organic/runs/294-human-vs-a8"))
    coverage = {}
    for expansion in ("FDN", "MH3"):
        out = OUT / "forks" / expansion
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        played, refused = {}, set()
        for root in roots:
            for path in sorted((root / "forks" / expansion).glob("c*.*")):
                if path.suffix == ".done" and json.loads(path.read_text()).get("refused"):
                    refused.add(int(path.stem[1:]))
                if path.suffix != ".jsonl":
                    continue
                records = []
                for line in path.read_text().splitlines():
                    try:
                        records.append(json.loads(line))
                    except ValueError:
                        break  # the last line of a game cut off by the session's end
                for end in (r for r in records if r.get("end")):
                    deal = int(path.stem[1:]) + end["deal"]
                    if deal in played:
                        raise RuntimeError(f"{expansion} deal {deal} was played twice: {played[deal]} and {path}")
                    played[deal] = str(path)
                    rows = [r for r in records if r["game"] == end["game"]]
                    (out / f"c{deal:06d}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
                    (out / f"c{deal:06d}.done").write_text(json.dumps({"chunk": deal, "games": 1}))
        missing = sorted(set(range(GAMES)) - set(played) - refused)
        coverage[expansion] = {"played": len(played), "refused": sorted(refused), "unfinished": missing}
    (OUT / "coverage.json").write_text(json.dumps(coverage, indent=2))
    print(json.dumps(coverage), flush=True)
    for expansion, c in coverage.items():
        if c["played"] < MIN_GAMES:
            raise SystemExit(f"{expansion}: only {c['played']} games, under the preregistered {MIN_GAMES}")


def write_report():
    data = json.loads((OUT / "summary.json").read_text())
    lines = ["", "### Human action agreement", "",
             "Same reconstructed menus, frozen raw networks. These partial menus can include illegal attack and block choices. For example, one FDN row offered Rune-Sealed Wall as an attacker even though defender normally prevents that action. Agreement is evidence of imitation on these reconstructed inputs. The exact native probe is the test of game decisions.", "",
             "| Set | Decision | Rows | Human | a7 network | M2 | Human − a7 (95% CI) |",
             "|---|---|---:|---:|---:|---:|---:|"]
    for expansion, replay in data["agreement"].items():
        for kind, m in replay["rows_by_situation"].items():
            if "/" in kind:
                continue
            lines.append(f"| {expansion} | {kind} | {m['rows']} | {m['human']:.1%} | {m['a7']:.1%} | {m['m2']:.1%} | {100*m['delta']:+.1f} ± {100*m['ci95']:.1f} pp |")
    lines += ["", "### Exact Dirac decisions", "",
              "Paired game continuations, six replicates per distinct action. The gain is averaged across sampled decisions, including agreements as zero. Rows labelled disagreement compare the named action pair only on actual disagreements. Intervals cluster by source game. The control is a8's alternative seed.", "",
              "| Set | Situation | Decisions | Games | Gain ± 95% CI (pp) | Control ± 95% CI (pp) |",
              "|---|---|---:|---:|---:|---:|"]
    significant = []
    for expansion, arm in data["native"].items():
        for kind, m in sorted(arm["situations"].items()):
            if m["games"] < 30:
                continue
            lines.append(f"| {expansion} | {kind} | {m['decisions']} | {m['games']} | {100*m['gain']:+.2f} ± {100*m['ci95']:.2f} | {100*m['control']:+.2f} ± {100*m['control_ci95']:.2f} |")
            if m["gain"] > m["simultaneous_halfwidth"] and abs(m["control"]) <= m["control_ci95"]:
                significant.append((expansion, kind, m["gain"]))
    for expansion, arm in data["native"].items():
        lines.append(f"\n{expansion} completed {arm['source_games']} source games with {arm['finish_panics']} continuation panics.")
    if (OUT / "coverage.json").exists():
        for expansion, c in json.loads((OUT / "coverage.json").read_text()).items():
            lines.append(f"\n{expansion}: of {GAMES} deals, {c['played']} played, {len(c['refused'])} refused by the engine, unfinished: {c['unfinished'] or 'none'}. Unfinished games are the longest ones, so leaving them out is not neutral.")
    lines += ["", "### Specific disagreements with positive paired outcomes", "",
              "Exploratory examples selected from all logged disagreements. Six replications and selection on the result are inadequate to certify an individual decision."]
    for expansion, arm in data["native"].items():
        selected = set()
        for case in arm["positive_cases"]:
            if case["kind"] in selected:
                continue
            selected.add(case["kind"])
            context = case["context"]
            def action(a):
                return " ".join(str(x) for x in (ACTIONS.get(a["kind"], f"kind {a['kind']}"), a.get("source"), a.get("target")) if x)
            lines.append(f"- {expansion}, turn {case['turn']}, {case['kind']}, life {context['life']}. a8 chose {action(context['a8'])}. The human model chose {action(context['human'])}. Continuation scores {np.mean(case['a8_results']):.1%} and {np.mean(case['human_results']):.1%}. Deciding hand {context['hand']}. Battlefield {context['battlefield']}.")
            if len(selected) >= 4:
                break
    outcome = ", ".join(f"{s} {k} ({100*g:+.2f} pp)" for s, k, g in significant) if significant else "No native situation clears the predeclared corrected interval and control rule."
    lines += ["", "**Verdict: diagnostic.** " + outcome, "",
              "All examples (including positive disagreements) and the full stratified estimates are in `organic/runs/294-human-vs-a8/summary.json`. No model was trained.", ""]
    report = ROOT / "experiments/2026-12-22_294_human-vs-a8.md"
    text = report.read_text()
    if "### Human action agreement" not in text:
        before, remainder = text.split("## 4. Results\n", 1)
        _, after = remainder.split("## 5. Verdict", 1)
        report.write_text((before + "## 4. Results\n" + "\n".join(lines) + "\n## 5. Verdict" + after).replace("## 5. Verdict\n\nPending.", "## 5. Verdict\n\nDiagnostic. See measured results above."))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=["agreement", "FDN", "MH3", "summarize", "collect", "collect-native", "report", "deal", "deals"])
    ap.add_argument("--games", type=int, default=600)
    ap.add_argument("--hours", type=float, default=1.5)
    ap.add_argument("--seed", type=int, default=29401)
    ap.add_argument("--cores", type=int, default=0)
    ap.add_argument("--expansion", choices=["FDN", "MH3"])
    ap.add_argument("--deal", type=int)
    ap.add_argument("--shard", type=int, default=0)
    ap.add_argument("--shards", type=int, default=3)
    a = ap.parse_args()
    a.cores = a.cores or int(float(os.environ.get("CORES", 2)))
    OUT.mkdir(parents=True, exist_ok=True)
    if a.mode == "agreement":
        agreement(a.games, a.seed)
    elif a.mode == "summarize":
        summarize()
    elif a.mode == "collect":
        collect()
    elif a.mode == "collect-native":
        collect_native()
    elif a.mode == "deal":
        one_deal(a.expansion, a.deal)
    elif a.mode == "deals":
        run_deals(a.shard, a.shards, a.hours, a.cores)
    elif a.mode == "report":
        write_report()
    else:
        native(a.mode, a.games, a.hours, a.seed, a.cores)


if __name__ == "__main__":
    main()
