#!/usr/bin/env python3
"""Claude Opus plays you in the a-line arena: a two-person table, you in the browser, Opus at the other seat.

    ./play/play-aline.sh                                    # the arena (it turns the script seat routes on)
    python3 play/opus_seat.py --open                        # your claude.ai subscription, via the Claude Code CLI
    pixi run -e cloud python play/opus_seat.py --backend api # or the Claude API (Console billing)

It keeps running as a small service on --port (default 8090): your seat link carries ?opus=<port>, and when a game
ends the arena's result panel shows "New game", which asks this service for the next game (two new random decks,
a new seed, so a new toss for who starts) and takes you to your new seat. --once plays one game and exits.

Opus sees only its own seat's redacted view (the same one the web client gets), the numbered legal moves and the
rules text of every card it has seen, and answers each decision with a short reason and "CHOICE: <n>" (the prompt
from play/llm_seat.py). A decision with one legal move is answered without asking. Credentials: the Claude Code
CLI signed in to your claude.ai account (`claude auth login`; counts against the plan's usage limits), or for
--backend api `ant auth login` / ANTHROPIC_API_KEY. Every decision is logged as one JSON line under --out (its reasons are there, not on screen,
so they don't give its hand away).
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from llm_seat import ROOT, SYSTEM, Prompter, http, load_oracle, parse_choice  # noqa: E402

MODEL = "claude-opus-5-5"


class Opus:
    def __init__(self, args):
        import anthropic  # only needed when Opus actually plays (not for --backend first)
        self.args = args
        self.client = anthropic.Anthropic(timeout=600.0, max_retries=4)

    def ask(self, prompt, n_options):
        t0 = time.time()
        resp = self.client.beta.messages.create(
            model=self.args.model,
            max_tokens=16000,
            system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": self.args.effort},
            # a policy decline is retried server-side on a fallback model instead of stopping the game
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        text = "".join(b.text for b in resp.content if b.type == "text")
        if resp.stop_reason == "refusal":
            text += "\n[refused]"
        u = resp.usage
        meta = {"model": resp.model, "stop_reason": resp.stop_reason, "input_tokens": u.input_tokens,
                "output_tokens": u.output_tokens}
        return parse_choice(text, n_options), text, time.time() - t0, meta


def find_claude_cli():
    """The Claude Code CLI: on PATH, else the copy the Claude desktop app ships."""
    import glob
    import shutil
    hit = shutil.which("claude")
    if hit:
        return hit
    found = sorted(glob.glob(os.path.expanduser(
        "~/Library/Application Support/Claude/claude-code/*/*/claude.app/Contents/MacOS/claude")), key=os.path.getmtime)
    if not found:
        sys.exit("no Claude Code CLI found: install it (https://claude.com/claude-code) or use --backend api")
    return found[-1]


class ClaudeCLI:
    """Opus through the Claude Code CLI, on your claude.ai subscription (its usage limits, no API billing).
    One headless call per decision: no tools, no MCP, no settings, no saved session, our own system prompt, run
    from an empty folder so no project instructions load."""

    def __init__(self, args):
        import tempfile
        self.args, self.cli, self.cwd = args, find_claude_cli(), tempfile.mkdtemp(prefix="opus-seat-")

    def ask(self, prompt, n_options):
        import subprocess
        t0 = time.time()
        cmd = [self.cli, "-p", prompt, "--model", self.args.model, "--effort", self.args.effort,
               "--system-prompt", SYSTEM, "--tools", "", "--strict-mcp-config", "--setting-sources", "",
               "--no-session-persistence", "--output-format", "json"]
        for i in range(4):
            r = subprocess.run(cmd, cwd=self.cwd, capture_output=True, text=True, timeout=900)
            try:
                out = json.loads(r.stdout)
            except ValueError:
                out = {"is_error": True, "result": (r.stdout + r.stderr)[-300:]}
            if not out.get("is_error"):
                break
            if "login" in str(out.get("result", "")).lower():
                sys.exit(f"Claude Code is not signed in: run  \"{self.cli}\" auth login  (your claude.ai account)")
            print(f"  [claude CLI error: {str(out.get('result'))[:200]}; retrying]", flush=True)
            time.sleep(10 * (i + 1))
        text = out.get("result") or ""
        u = out.get("usage") or {}
        meta = {"model": ",".join(out.get("modelUsage") or {}) or self.args.model, "input_tokens": u.get("input_tokens"),
                "output_tokens": u.get("output_tokens")}
        return parse_choice(text, n_options), text, time.time() - t0, meta


class First:
    """Plumbing test: always the first legal move, no model."""

    def ask(self, prompt, n_options):
        return 0, "CHOICE: 0", 0.0, {}


class Games:
    """Starts two-person tables on the arena and plays Opus's seat at each, one thread per game."""

    def __init__(self, args, brain, prompter):
        self.args, self.brain, self.prompter = args, brain, prompter
        self.lock = threading.Lock()  # one writer for --out

    def new(self):
        """Create a table (random decks unless --deck/--opus-deck, a fresh seed) and start playing it; returns your
        seat's link."""
        a = self.args
        body = {"format": "constructed", "humans": 2, "mulligans": a.mulligans, "hand_smoother": 0 if a.plain_hands else 3}
        if a.deck:
            body["human_deck"] = a.deck
        if a.opus_deck:
            body["bot_deck"] = a.opus_deck
        g = http("POST", a.server + "/api/games", body)
        seats = g.get("seats") or []
        if len(seats) < 2:
            raise RuntimeError(f"the arena gave {len(seats)} person seat(s), not 2: {json.dumps(g)[:300]}")
        base = f"{a.server}/api/sbv2/v1/tables/{g['table']}/matches/{g['match']}"
        try:
            http("GET", base + "/state", token=seats[1]["token"])
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise RuntimeError("this arena has no script seat routes: restart it with play/play-aline.sh "
                                   "(on since 2026-12-15) or pass -sbv2")
            raise
        link = a.server + seats[0]["join"] + (f"&opus={a.port}" if a.port else "")
        print(f"\ntable {g['table']} (seed {g.get('seed')}): your seat {link}", flush=True)
        th = threading.Thread(target=self.play, args=(g, seats[1]), daemon=not a.once)
        th.start()
        return link, th

    def play(self, g, seat):
        a, t, k, tok, me = self.args, g["table"], g["match"], seat["token"], seat["seat"]
        base = f"{a.server}/api/sbv2/v1/tables/{t}/matches/{k}"
        seen, last_id, n_asked, think_s, v, last_move = set(), None, 0, 0.0, {}, time.time()
        try:
            while True:
                st = http("GET", base + "/state", token=tok)
                req = (st or {}).get("request")
                if req is None or req["request_id"] == last_id:
                    try:
                        v = http("GET", f"{a.server}/api/tables/{t}/matches/{k}/view", token=tok) or {}
                    except urllib.error.HTTPError as e:
                        if e.code != 404:  # 404: the match has not started yet
                            raise
                        v = {}
                    if v.get("over"):
                        break
                    if time.time() - last_move > 6 * 3600:  # abandoned: stop polling
                        print(f"  [{t}] no move for 6 h; leaving the table", flush=True)
                        return
                    time.sleep(0.25)
                    continue
                last_move = time.time()
                dec = req["decision"]
                cands = dec.get("candidates") or []
                labels = ((dec.get("extensions") or {}).get("x_gorge_human_v1") or {}).get("labels") or {}
                rec = {"table": t, "request_id": req["request_id"], "n_options": len(cands)}
                if len(cands) == 1:
                    pick = cands[0]["candidate_id"]
                else:
                    prompt = self.prompter.render(dec, seen)
                    pick, text, dt, meta = self.brain.ask(prompt, len(cands))
                    if pick is None:
                        pick, text2, dt2, meta = self.brain.ask(prompt + "\n\nAnswer with a valid option number.", len(cands))
                        text, dt = text + "\n--retry--\n" + text2, dt + dt2
                        if pick is None:
                            pick, rec["fallback"] = cands[0]["candidate_id"], True
                    n_asked, think_s = n_asked + 1, think_s + dt
                    rec.update(prompt=prompt, response=text, seconds=round(dt, 2), **meta)
                    print(f"  [{t}] Opus: {labels.get(str(pick), pick)}  ({dt:.1f} s)", flush=True)
                    if a.verbose:
                        print("    " + text.strip().replace("\n", "\n    "), flush=True)
                rec.update(pick=pick, label=labels.get(str(pick)))
                self.log(rec)
                try:
                    http("POST", base + "/send", {"request_id": req["request_id"], "candidate_id": pick}, token=tok)
                except urllib.error.HTTPError as e:
                    print(f"  [{t}] send refused ({e.code}): {e.read()[:200]!r}", flush=True)
                last_id = req["request_id"]
        except Exception as e:  # one game's failure must not take the service down
            print(f"  [{t}] stopped: {e!r}", flush=True)
            return
        w = v.get("winner")
        res = "draw" if v.get("draw") or w is None else ("Opus wins" if w == me else "you win")
        summary = {"table": t, "result": res, "turns": v.get("turn"), "opus_decisions": n_asked,
                   "opus_think_s": round(think_s, 1), "life": [p.get("life") for p in v.get("players") or []]}
        self.log({"summary": summary})
        print(f"  [{t}] {res} on turn {v.get('turn')}.  {json.dumps(summary)}", flush=True)

    def log(self, rec):
        with self.lock, open(self.args.out, "a") as out:
            out.write(json.dumps(rec) + "\n")


def serve(games, port):
    """POST /new -> {"join": your seat link}: the arena's "New game" button at an Opus table calls this."""

    class H(BaseHTTPRequestHandler):
        def cors(self, code):
            self.send_response(code)
            self.send_header("Access-Control-Allow-Origin", "*")  # the arena page is another port on this machine
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "content-type")
            self.send_header("content-type", "application/json")
            self.end_headers()

        def do_OPTIONS(self):
            self.cors(204)

        def do_GET(self):
            self.cors(200)
            self.wfile.write(json.dumps({"opus": True, "model": games.args.model}).encode())

        def do_POST(self):
            if self.path.split("?")[0] != "/new":
                self.cors(404)
                return
            try:
                link, _ = games.new()
                self.cors(200)
                self.wfile.write(json.dumps({"join": link}).encode())
            except Exception as e:
                self.cors(502)
                self.wfile.write(json.dumps({"error": str(e)}).encode())

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    print(f"Opus service on http://127.0.0.1:{port} (New game at the end of a game asks it for the next one)", flush=True)
    srv.serve_forever()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--server", default="http://127.0.0.1:8081")
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--effort", default="low", choices=["low", "medium", "high", "xhigh", "max"],
                    help="how hard Opus thinks per decision: low is a few seconds a move, high much slower")
    ap.add_argument("--deck", help="your deck id (GET /api/decks); default random each game")
    ap.add_argument("--opus-deck", help="Opus's deck id; default random each game")
    ap.add_argument("--mulligans", type=int, default=2)
    ap.add_argument("--plain-hands", action="store_true", help="deal opening hands without the smoother, which is on as in the lobby")
    ap.add_argument("--backend", default="claude", choices=["claude", "api", "first"],
                    help="claude = the Claude Code CLI on your claude.ai subscription (default); api = the Claude API "
                         "(ant auth login or ANTHROPIC_API_KEY, billed to the Console account); first = plumbing test")
    ap.add_argument("--port", type=int, default=8090, help="the New game service's port")
    ap.add_argument("--once", action="store_true", help="play one game and exit (no New game service)")
    ap.add_argument("--open", action="store_true", help="open your seat in the default browser")
    ap.add_argument("--out", default=os.path.join(ROOT, "play", "data-aline", "opus_games.jsonl"))
    ap.add_argument("-v", "--verbose", action="store_true", help="also print Opus's reasons (spoils its hand)")
    args = ap.parse_args()
    if args.once:
        args.port = 0

    brain = {"claude": ClaudeCLI, "api": Opus, "first": lambda a: First()}[args.backend](args)
    games = Games(args, brain, Prompter(load_oracle(), detail_refs=True))
    print(f"Opus ({args.model}, effort {args.effort}, backend {args.backend}) on {args.server}", flush=True)
    try:
        link, th = games.new()
    except RuntimeError as e:
        sys.exit(str(e))
    print(f"\n  Your seat:  {link}\n", flush=True)
    if args.open:
        webbrowser.open(link)
    if args.once:
        th.join()
    else:
        serve(games, args.port)


if __name__ == "__main__":
    sys.exit(main())
