#!/usr/bin/env python3
"""A local LLM plays the human seat of the a-line arena against one of its bots.

    ./play/play-aline.sh -sbv2            # the arena, with the script seat routes turned on
    lms load google/gemma-4-12b-qat       # LM Studio's local server (port 1234)
    python3 play/llm_seat.py --bot c1-po --games 1

Each decision the arena offers the seat (its own redacted view plus numbered legal moves, the same labels the web
client shows) becomes a prompt; the model answers with a short reason and "CHOICE: <n>". Card rules text comes from the
local Forge scripts (gorge-organic/.cards/cardsfolder). A decision with one legal move is answered without the model.
Every decision is logged as one JSON line under --out; watch a game live at the printed spectator link.
"""
import argparse
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CARDS = os.path.join(ROOT, "gorge-organic", ".cards", "cardsfolder")
ORACLE_CACHE = os.path.join(ROOT, "play", "data-aline", "oracle_cache.json")


def http(method, url, body=None, token=None, timeout=60):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("content-type", "application/json")
    if token:
        req.add_header("authorization", "Bearer " + token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else None


def load_oracle():
    """name -> {cost, types, pt, text}, from the local Forge card scripts (cached)."""
    if os.path.exists(ORACLE_CACHE):
        with open(ORACLE_CACHE) as f:
            return json.load(f)
    out = {}
    for letter in sorted(os.listdir(CARDS)):
        d = os.path.join(CARDS, letter)
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            if not fn.endswith(".txt"):
                continue
            rec = {}
            try:
                with open(os.path.join(d, fn), encoding="utf-8", errors="replace") as f:
                    for line in f:
                        if line.startswith("ALTERNATE"):
                            break  # first face only
                        k, _, v = line.rstrip("\n").partition(":")
                        if k in ("Name", "ManaCost", "Types", "PT", "Oracle") and k not in rec:
                            rec[k] = v
            except OSError:
                continue
            if "Name" in rec:
                out[rec["Name"]] = {"cost": rec.get("ManaCost", ""), "types": rec.get("Types", ""),
                                    "pt": rec.get("PT", ""), "text": rec.get("Oracle", "").replace("\\n", " ")}
    os.makedirs(os.path.dirname(ORACLE_CACHE), exist_ok=True)
    with open(ORACLE_CACHE, "w") as f:
        json.dump(out, f)
    return out


def ref_details(observation):
    """object_id -> its state in plain words (P/T, tapped, sick, damage, counters), from the protocol observation the
    decision carries. Two cards of one name in the same state get #1, #2, ... so a move names exactly one of them."""
    out, groups = {}, {}
    for p in (observation or {}).get("players") or []:
        for o in p.get("battlefield") or []:
            oid = o.get("object_id")
            if not oid:
                continue
            ch, pm, bits = o.get("characteristics") or {}, o.get("permanent") or {}, []
            if ch.get("power") is not None and ch.get("toughness") is not None:
                bits.append(f"{ch['power']}/{ch['toughness']}")
            if pm.get("tapped"):
                bits.append("tapped")
            if pm.get("summoning_sick") and "creature" in (ch.get("types") or []):
                bits.append("summoning sick")
            if pm.get("damage"):
                bits.append(f"{pm['damage']} damage")
            for k, n in sorted((pm.get("counters") or {}).items()):
                bits.append(f"{n} {k} counter{'s' if n != 1 else ''}")
            out[oid] = bits
            groups.setdefault((o.get("card_name"), o.get("controller_seat"), tuple(bits)), []).append(oid)
    for ids in groups.values():
        if len(ids) > 1:
            for k, oid in enumerate(sorted(ids)):
                out[oid] = out[oid] + [f"#{k + 1}"]
    return out


def who(ref, viewer, details=None):
    """A plain name for a protocol ObjectRef / TargetRef / seat. With details (ref_details), a permanent also says
    its state, so two cards of one name are told apart."""
    if ref is None:
        return None
    if isinstance(ref, str):
        return "you" if ref == viewer else "the opponent"
    if "player" in ref:
        return "you" if ref["player"] == viewer else "the opponent"
    obj = ref.get("object", ref)
    name = obj.get("card_name", "?")
    owner = obj.get("controller_seat") or obj.get("owner_seat")
    side = None if owner is None else ("yours" if owner == viewer else "opponent's")
    extra = (details or {}).get(obj.get("object_id")) or []
    words = [w for w in [side] + extra if w]
    return name + (f" ({', '.join(words)})" if words else "")


def describe(c, label, viewer, details=None):
    """One option in plain words. The arena's labels are written for the web client, where the board gives the
    context; combat and target options need their meaning spelled out (in the protocol a null defender is NOT
    attacking and a null attacker is NOT blocking)."""
    sem = c.get("semantic") or {}
    kind = sem.get("kind")
    if kind == "declare_attack":
        a = who(sem.get("attacker"), viewer, details)
        d = sem.get("defender")
        return f"{a} does NOT attack" if d is None else f"{a} ATTACKS {who(d, viewer, details)}"
    if kind == "declare_block":
        b, a = who(sem.get("blocker"), viewer, details), sem.get("attacker")
        return f"{b} does NOT block" if a is None else f"{b} BLOCKS {who(a, viewer, details)}"
    if kind == "choose_target":
        return f"target {who(sem.get('target'), viewer, details)}" + (f" for {who(sem.get('source'), viewer, details)}" if sem.get("source") else "")
    if kind == "finish_target_selection":
        return f"done choosing targets ({sem.get('selected_count', 0)} chosen)"
    if kind in ("pass", "mulligan") and label:
        return label
    # Anything else: the action's name and its plain fields, then the arena's label (a card name or short text).
    extras = []
    for k, v in sem.items():
        if k == "kind" or k in ("slot", "selected_count", "minimum", "maximum", "mode_count", "option_count",
                                "card_count", "card_index", "count", "face") or v is None:
            continue
        if isinstance(v, dict):
            v = who(v, viewer, details)
            if k in ("source", "card") and label and label.startswith(v.split(" (")[0]):
                continue  # the label already names it
        elif isinstance(v, list):
            v = json.dumps(v)
        extras.append(f"{k.replace('_', ' ')} {v}")
    head = kind.replace("_", " ") if kind else "option"
    text = f"[{head}{': ' + ', '.join(extras) if extras else ''}]"
    return f"{text} {label}" if label else (text if extras or kind else (c.get("display_text") or "?"))


class Prompter:
    def __init__(self, oracle, detail_refs=False):
        self.oracle = oracle
        self.detail_refs = detail_refs  # moves name each permanent's state (opus_seat); off keeps llm_seat's prompt

    def card_text(self, name):
        o = self.oracle.get(name)
        if not o:
            return ""
        bits = [o["cost"] and o["cost"] != "no cost" and "{" + o["cost"].replace(" ", "}{") + "}", o["types"], o["pt"] and "(" + o["pt"] + ")",
                o["text"]]
        return " | ".join(b for b in bits if b)

    def perm(self, c):
        s = c.get("name", "?")
        if "Creature" in (c.get("types") or ""):
            s += f" {c.get('power', 0)}/{c.get('toughness', 0)}"
        flags = [f for f, on in (("tapped", c.get("tapped")), ("summoning sick", c.get("summon_sick")),
                                 ("attacking", c.get("attacking")), ("blocking", c.get("blocking"))) if on]
        if c.get("damage"):
            flags.append(f"{c['damage']} damage")
        if c.get("counters"):
            flags.append("counters " + json.dumps(c["counters"]))
        if flags:
            s += " [" + ", ".join(flags) + "]"
        return s

    def render(self, dec, seen_cards):
        ext = dec.get("extensions") or {}
        view = (ext.get("x_gorge_view_v1") or {}).get("view") or {}
        human = ext.get("x_gorge_human_v1") or {}
        me = view.get("viewer", 0)
        lines = [f"Turn {view.get('turn')}, {view.get('phase')} phase, {view.get('step')} step. "
                 f"It is {'YOUR' if view.get('active') == me else 'the OPPONENT' + chr(39) + 's'} turn."]
        for p in view.get("players") or []:
            who = "You" if p.get("seat") == me else "Opponent"
            lines.append(f"\n== {who}: life {p.get('life')}, library {p.get('library_size')}, "
                         f"hand {p.get('hand_size')}, graveyard {p.get('graveyard_size')}")
            if p.get("hand"):
                lines.append("Hand: " + "; ".join(c.get("name", "?") + ("" if c.get("mana_cost") in (None, "", "no cost") else f" ({c['mana_cost']})")
                                               for c in p["hand"]))
            bf = p.get("battlefield") or []
            lands = [c for c in bf if "Land" in (c.get("types") or "") and "Creature" not in (c.get("types") or "")]
            other = [c for c in bf if c not in lands]
            if lands:
                untapped = sum(1 for c in lands if not c.get("tapped"))
                lines.append(f"Lands ({untapped} untapped of {len(lands)}): " + ", ".join(c.get("name", "?") for c in lands))
            if other:
                lines.append("Battlefield: " + "; ".join(self.perm(c) for c in other))
            if p.get("graveyard"):
                lines.append("Graveyard: " + ", ".join(c.get("name", "?") for c in p["graveyard"]))
            if p.get("exile"):
                lines.append("Exile: " + ", ".join(c.get("name", "?") for c in p["exile"]))
            for c in (p.get("hand") or []) + bf + (p.get("graveyard") or []):
                seen_cards.add(c.get("name"))
        stack = view.get("stack") or []
        if stack:
            lines.append("\nStack (top first): " + "; ".join(
                str(s.get("name") or s.get("label") or s.get("text") or s) for s in stack))
            for s in stack:
                if s.get("name"):
                    seen_cards.add(s.get("name"))
        log = human.get("log") or []
        if log:
            lines.append("\nRecent events:\n" + "\n".join("- " + str(e) for e in log[-12:]))
        ctx = dec.get("context") or {}
        ask = ctx.get("text") or ctx.get("purpose") or ctx.get("kind")
        labels = human.get("labels") or {}
        viewer = (dec.get("observation") or {}).get("viewer")
        cands = dec.get("candidates") or []
        details = ref_details(dec.get("observation")) if self.detail_refs else None
        opts = [f"{c['candidate_id']}: {describe(c, labels.get(str(c['candidate_id'])), viewer, details)}" for c in cands]
        kinds = {(c.get("semantic") or {}).get("kind") for c in cands}
        if "declare_attack" in kinds:
            ask = "declare attackers: choose whether this creature attacks"
        elif "declare_block" in kinds:
            ask = "declare blockers: choose what this creature blocks, if anything"
        texts = [f"- {n}: {self.card_text(n)}" for n in sorted(x for x in seen_cards if x) if self.card_text(n)]
        return ("\n".join(lines) + "\n\nCard reference:\n" + "\n".join(texts) +
                f"\n\nDecision ({ask}). Your options:\n" + "\n".join(opts) +
                "\n\nThink briefly (at most three sentences), then end with one line: CHOICE: <number>")


SYSTEM = ("You are an expert Magic: The Gathering player playing a two-player Limited game (Foundations set, 40-card "
          "decks, 20 life). Play to win. Mana is paid automatically when you cast a spell. Passing priority moves the "
          "game on; attack and block when it is good for you.")


def chat(args, prompt, effort, max_tokens, tries=6):
    """One chat call; LM Studio errors (its engine drops requests when the machine is overloaded) are retried."""
    body = {"model": args.model, "temperature": args.temperature, "max_tokens": max_tokens, "reasoning_effort": effort,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]}
    for i in range(tries):
        try:
            r = http("POST", args.llm + "/v1/chat/completions", body, timeout=900)
            msg, usage = r["choices"][0]["message"], r.get("usage") or {}
            return (msg.get("content") or "", msg.get("reasoning_content") or "",
                    (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0))
        except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
            if i == tries - 1:
                raise
            detail = e.read()[:200] if isinstance(e, urllib.error.HTTPError) else e
            print(f"  LLM call failed ({detail}); retrying in {15 * (i + 1)} s", flush=True)
            time.sleep(15 * (i + 1))


def parse_choice(text, n_options):
    m = re.findall(r"CHOICE:\s*(\d+)", text)
    pick = int(m[-1]) if m else None
    return pick if pick is not None and 0 <= pick < n_options else None


def ask_llm(args, prompt, n_options):
    """The model's pick. With thinking on, the first call may spend at most --think-budget tokens (thinking plus
    answer); if it is cut off before answering, a second call with thinking off gets its notes and must decide."""
    t0 = time.time()
    if args.thinking == "none":
        text, reasoning, rtok = chat(args, prompt, "none", args.max_tokens)
        cut = False
    else:
        text, reasoning, rtok = chat(args, prompt, args.thinking, args.think_budget)
        cut = parse_choice(text, n_options) is None
        if cut:
            notes = (reasoning or text).strip()
            text2, _, _ = chat(args, prompt + "\n\nYour thinking so far (stopped at the thinking budget):\n" + notes +
                               "\n\nNow decide. End with one line: CHOICE: <number>", "none", args.max_tokens)
            text = text + "\n--after budget--\n" + text2
    meta = {"reasoning": reasoning, "reasoning_tokens": rtok, "budget_cut": cut}
    return parse_choice(text, n_options), text, time.time() - t0, meta


def first_request(args, tok, t, k=1, tries=120):
    base = f"{args.server}/api/sbv2/v1/tables/{t}/matches/{k}"
    for _ in range(tries):
        req = (http("GET", base + "/state", token=tok) or {}).get("request")
        if req:
            return req
        time.sleep(0.25)
    raise RuntimeError(f"table {t}: no decision offered")


def starting_seat(args, human_deck, bot_deck, seed):
    """Which seat (0 = the LLM's) the seeded toss puts on the play: a throwaway table, read at its first decision
    (the pregame mulligan, where the view's active seat is the starting player), then conceded."""
    g = http("POST", args.server + "/api/games", {"format": "constructed", "bot_policy": args.probe_bot,
             "mulligans": args.mulligans, "human_deck": human_deck, "bot_deck": bot_deck, "seed": seed})
    req = first_request(args, g["token"], g["table"])
    view = req["decision"]["extensions"]["x_gorge_view_v1"]["view"]
    # A concede is refused at the pregame mulligan ("stale"), so keep the hand and concede at the next decision.
    send = f"{args.server}/api/sbv2/v1/tables/{g['table']}/matches/1/send"
    http("POST", send, {"request_id": req["request_id"], "candidate_id": req["decision"]["candidates"][0]["candidate_id"]},
         token=g["token"])
    for _ in range(120):
        nxt = (http("GET", send[:-len("send")] + "state", token=g["token"]) or {}).get("request")
        if nxt and nxt["request_id"] != req["request_id"]:
            http("POST", send, {"request_id": nxt["request_id"], "x_gorge_human_v1": {"concede": True}}, token=g["token"])
            break
        time.sleep(0.25)
    return view["active"]


def play_game(args, prompter, out, human_deck=None, bot_deck=None, seed=None):
    body = {"format": "constructed", "bot_policy": args.bot, "mulligans": args.mulligans}
    if human_deck:
        body.update(human_deck=human_deck, bot_deck=bot_deck)
    if seed is not None:
        body["seed"] = seed
    g = http("POST", args.server + "/api/games", body)
    if seed is not None and g.get("seed") != seed:
        sys.exit(f"server ignored the seed ({g.get('seed')} != {seed}): rebuild the arena (play/play-aline.sh)")
    t, k, tok = g["table"], g["match"], g["token"]
    base = f"{args.server}/api/sbv2/v1/tables/{t}/matches/{k}"
    print(f"game {t}: {args.model} vs {args.bot}; watch at {args.server}/t/{t}", flush=True)
    last_id, seen, n_llm, n_fallback, llm_s, t_start = None, set(), 0, 0, 0.0, time.time()
    on_play = None  # did the LLM take the first turn? (turn 1's active seat)
    start_llm = None  # the same, read from the pregame view
    n_cut = 0  # decisions where thinking hit the budget
    while True:
        st = http("GET", base + "/state", token=tok)
        req = (st or {}).get("request")
        if req is None or req["request_id"] == last_id:
            try:
                v = http("GET", f"{args.server}/api/tables/{t}/matches/{k}/view", token=tok)
            except urllib.error.HTTPError as e:
                if e.code != 404:  # 404: the match has not started yet
                    raise
                v = {}
            if v.get("over"):
                break
            time.sleep(0.25)
            continue
        dec = req["decision"]
        dview = ((dec.get("extensions") or {}).get("x_gorge_view_v1") or {}).get("view") or {}
        if start_llm is None:
            start_llm = dview.get("active") == dview.get("viewer")
        if on_play is None and (dview.get("turn") or 0) >= 1:
            on_play = dview.get("turn") == 1 and dview.get("active") == dview.get("viewer")
        cands = dec.get("candidates") or []
        rec = {"table": t, "request_id": req["request_id"], "n_options": len(cands)}
        if len(cands) == 1:
            pick = cands[0]["candidate_id"]
        else:
            prompt = prompter.render(dec, seen)
            pick, text, dt, meta = ask_llm(args, prompt, len(cands))
            if pick is None:  # one retry, then the first option
                pick, text2, dt2, _ = ask_llm(args, prompt + "\n\nAnswer with a valid option number.", len(cands))
                text, dt = text + "\n--retry--\n" + text2, dt + dt2
                if pick is None:
                    pick, n_fallback = cands[0]["candidate_id"], n_fallback + 1
            n_llm, llm_s = n_llm + 1, llm_s + dt
            labels = ((dec.get("extensions") or {}).get("x_gorge_human_v1") or {}).get("labels") or {}
            rec.update(prompt=prompt, response=text, seconds=round(dt, 2), label=labels.get(str(pick)), **meta)
            n_cut += meta["budget_cut"]
            if args.verbose:
                print(f"  [{n_llm}] {labels.get(str(pick), pick)}  ({dt:.1f}s)", flush=True)
        rec["pick"] = pick
        out.write(json.dumps(rec) + "\n")
        out.flush()
        try:
            http("POST", base + "/send", {"request_id": req["request_id"], "candidate_id": pick}, token=tok)
        except urllib.error.HTTPError as e:
            print(f"  send refused ({e.code}): {e.read()[:200]!r}", flush=True)
        last_id = req["request_id"]
    winner = v.get("winner")
    res = "draw" if v.get("draw") or winner is None else ("llm" if winner == g["seat"] else "bot")
    summary = {"table": t, "result": res, "seed": g.get("seed"), "llm_deck": human_deck, "bot_deck": bot_deck,
               "llm_on_play": on_play, "llm_start_pregame": start_llm, "turns": v.get("turn"), "llm_decisions": n_llm, "fallbacks": n_fallback, "budget_cuts": n_cut,
               "llm_seconds": round(llm_s, 1), "wall_seconds": round(time.time() - t_start, 1),
               "life": [p.get("life") for p in v.get("players") or []]}
    out.write(json.dumps({"summary": summary}) + "\n")
    print(json.dumps(summary), flush=True)
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default="http://127.0.0.1:8081")
    ap.add_argument("--llm", default="http://127.0.0.1:1234", help="OpenAI-compatible server (LM Studio)")
    ap.add_argument("--model", default="google/gemma-4-12b-qat")
    ap.add_argument("--bot", default="c1-po")
    ap.add_argument("--games", type=int, default=1, help="unpaired games (random decks and seed)")
    ap.add_argument("--pairs", type=int, default=0,
                    help="paired games instead: each pair is two games on one seed with the two decks swapped")
    ap.add_argument("--probe-bot", default="c1-po", help="bot seated at the throwaway toss-probe tables")
    ap.add_argument("--seed", type=int, default=2026, help="seed of the pair seeds and deck draws")
    ap.add_argument("--mulligans", type=int, default=2)
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--max-tokens", type=int, default=400)
    ap.add_argument("--thinking", default="none",
                    help="reasoning_effort sent to the server: none (no thinking, fast) or low/medium/high (thinking on)")
    ap.add_argument("--think-budget", type=int, default=400,
                    help="with thinking on: most tokens (thinking + answer) per decision before it must decide")
    ap.add_argument("--out", default=os.path.join(ROOT, "play", "data-aline", "llm_games.jsonl"))
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    prompter = Prompter(load_oracle())
    pts = {"llm": 1.0, "draw": 0.5, "bot": 0.0}
    with open(args.out, "a") as out:
        if args.pairs:
            decks = [d["id"] for d in http("GET", args.server + "/api/decks") if d.get("format") == "constructed"]
            rng = random.Random(args.seed)
            scores = []
            for i in range(args.pairs):
                seed, (a, b) = rng.getrandbits(63), rng.sample(decks, 2)
                # Game 2 swaps the decks and keeps the same DECK on the play: its seed is the first after game 1's
                # whose toss starts the other seat. Shuffles differ (they are keyed by seat), matchup and play/draw
                # are mirrored.
                start1 = starting_seat(args, a, b, seed)
                seed2 = seed + 1
                while starting_seat(args, b, a, seed2) == start1:
                    seed2 += 1
                on_play_deck = a if start1 == 0 else b
                print(f"pair {i + 1}: decks {a} / {b}; {on_play_deck} on the play; seeds {seed}, {seed2}", flush=True)
                r1 = play_game(args, prompter, out, a, b, seed)
                r2 = play_game(args, prompter, out, b, a, seed2)
                scores.append((pts[r1["result"]] + pts[r2["result"]]) / 2)
                out.write(json.dumps({"pair": i + 1, "seeds": [seed, seed2], "decks": [a, b], "on_play_deck": on_play_deck,
                                      "results": [r1["result"], r2["result"]], "score": scores[-1]}) + "\n")
                n = len(scores)
                mean = sum(scores) / n
                sd = (sum((x - mean) ** 2 for x in scores) / (n - 1)) ** 0.5 if n > 1 else float("nan")
                print(f"after {n} pairs: {args.model} score {mean:.3f} +- {1.96 * sd / n ** 0.5:.3f} "
                      f"[{args.model} sweeps {scores.count(1.0)}, splits {scores.count(0.5)}, "
                      f"{args.bot} sweeps {scores.count(0.0)}]", flush=True)
        else:
            tally = {"llm": 0, "bot": 0, "draw": 0}
            for _ in range(args.games):
                tally[play_game(args, prompter, out)["result"]] += 1
                print(f"so far: {args.model} {tally['llm']} - {tally['bot']} {args.bot} ({tally['draw']} draws)",
                      flush=True)


if __name__ == "__main__":
    sys.exit(main())
