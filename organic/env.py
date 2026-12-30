"""Python side of the organic library (gorge-organic/organic): many dirac games at once, one batched decision per step.

    env = Env(decks=[...], batch=256)
    obs = env.reset()
    while True:
        actions = pick(obs)              # one option index per slot (ignored for inactive slots)
        obs = env.step(actions)          # obs["end_*"] report games that just finished

Every observation is the deciding player's view only (the library enforces it and its tests check it).
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cores  # noqa: E402
try:  # macOS: MPS memory cap, heavy scripts only via the queue (2026-12-15 panic)
    import heavy_guard  # noqa: E402
except ImportError:  # cloud bundles (Linux) may not pack it; on the Mac it must be there
    if sys.platform == "darwin":
        raise
else:
    heavy_guard.check()

# Fit the process to its CPU budget (CORES, else the container's limit) before the Go engine starts: Go reads
# GOMAXPROCS only from the environment the process started with, so this may re-execute the script once. Logs a
# "[cores] budget=..." line on stderr. See organic/cores.py.
cores.setup()

ROOT = Path(__file__).resolve().parents[1]
# Exp 196: every run names its library. The default file is from 8 Dec, before both game corrections, and a run that
# silently loaded it played the old rules. lib() refuses to load it unless ORGANIC_LIB is set (or MTG_SMOKE=1).
LIB_EXPLICIT = "ORGANIC_LIB" in os.environ
LIB = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
CARDS = os.environ.get("GORGE_CARDS", str(ROOT / "gorge-organic/.cards"))
SAMPLE_DECKS = ROOT / "draft-zero/assets/sample/decks"

_lib = None


def _pprof_at_exit(L) -> None:
    """Exp 254: with ORGANIC_PPROF set, the library starts Go's profiler when it loads; stop it at exit so the last
    CPU segment and the allocation profile are written (organic/runs/pprof/<QUEUE_JOB_ID>/ unless ORGANIC_PPROF_DIR
    says where). A process killed by a signal skips atexit: set ORGANIC_PPROF_SEGMENT=60 to keep all but the last
    minute. Libraries built before 254 lack the call and ignore the setting (a warning says so)."""
    if os.environ.get("ORGANIC_PPROF", "0") in ("", "0"):
        return
    if not hasattr(L, "org_pprof_stop"):
        print(f"organic/env.py: ORGANIC_PPROF is set but {LIB.name} has no profiler (built before exp 254)",
              file=sys.stderr)
        return
    import atexit
    L.org_pprof_stop.restype = ctypes.c_int
    atexit.register(L.org_pprof_stop)


def lib():
    global _lib
    if _lib is None:
        if not LIB_EXPLICIT and os.environ.get("MTG_SMOKE") != "1":
            raise SystemExit(
                "organic/env.py: ORGANIC_LIB is not set. Name the game library this run plays (e.g. "
                "ORGANIC_LIB=organic/liborganic-193.dylib); the default liborganic.dylib is from 8 Dec, before the "
                "game corrections (exp 196). For a hand smoke only, MTG_SMOKE=1 allows the default.")
        # On macOS Apple Silicon, Go's SIGURG async preemption interrupts Accelerate cblas_sgemm mid-AMX
        # and silently corrupts ~0.2% of concurrent GoNet.Forward calls (found during exp 090 review).
        # Setting GODEBUG=asyncpreemptoff=1 before loading the Go shared library fixes it at zero cost.
        if sys.platform == "darwin":
            gd = os.environ.get("GODEBUG", "")
            if "asyncpreemptoff=" not in gd:
                os.environ["GODEBUG"] = (gd + "," if gd else "") + "asyncpreemptoff=1"
        L = ctypes.CDLL(str(LIB))
        L.org_new.restype = ctypes.c_int64
        L.org_new.argtypes = [ctypes.c_char_p]
        L.org_spec.restype = ctypes.c_void_p
        L.org_spec.argtypes = [ctypes.c_int64]
        L.org_stats.restype = ctypes.c_void_p
        L.org_stats.argtypes = [ctypes.c_int64]
        L.org_last_error.restype = ctypes.c_void_p
        L.org_free_string.argtypes = [ctypes.c_void_p]
        L.org_cards.argtypes = [ctypes.c_int64] + [ctypes.c_void_p] * 5
        if hasattr(L, "org_cards_x"):  # exp 227
            L.org_cards_x.argtypes = [ctypes.c_int64] + [ctypes.c_void_p] * 3
        L.org_bind.argtypes = [ctypes.c_int64, ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
        L.org_reset.argtypes = [ctypes.c_int64]
        L.org_step.argtypes = [ctypes.c_int64, ctypes.c_void_p]
        L.org_free.argtypes = [ctypes.c_int64]
        L.org_bind_search.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        L.org_search_reset.argtypes = [ctypes.c_int64]
        L.org_search_step.argtypes = [ctypes.c_int64]
        L.org_bind_record.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        L.org_search_flush.argtypes = [ctypes.c_int64]
        L.org_bind_peek.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        L.org_pool_colours.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_int]
        if hasattr(L, "org_bind_record_act"):  # 074: libraries built before it lack the call
            L.org_bind_record_act.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        if hasattr(L, "org_bind_record_q"):  # 085: libraries built before it lack the call
            L.org_bind_record_q.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        if hasattr(L, "org_bind_record_after"):  # 203: libraries built before it lack the call
            L.org_bind_record_after.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_int]
        if hasattr(L, "org_bind_record_after275"):  # 275: libraries built before it lack the call
            L.org_bind_record_after275.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_int]
        if hasattr(L, "org_open_log"):  # 090: libraries built before it lack the call
            L.org_open_log.restype = ctypes.c_void_p
            L.org_open_log.argtypes = [ctypes.c_int64]
        if hasattr(L, "org_bind_peek_lib"):  # 272: libraries built before it lack the call
            L.org_bind_peek_lib.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p]
        if hasattr(L, "org_bind_deck"):  # 099: libraries built before it lack the call
            L.org_bind_deck.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p]
        if hasattr(L, "org_luck_log"):  # 168: libraries built before it lack the call
            L.org_luck_log.restype = ctypes.c_void_p
            L.org_luck_log.argtypes = [ctypes.c_int64]
        if hasattr(L, "org_build_info"):  # 196: libraries built before it lack the call
            L.org_build_info.restype = ctypes.c_void_p
        if hasattr(L, "org_set_go_net"):  # 069: libraries built before it lack the call
            L.org_set_go_net.argtypes = [ctypes.c_int64, ctypes.c_int, ctypes.c_char_p]
        _pprof_at_exit(L)  # 254
        _lib = L
    return _lib


def _take_string(ptr) -> str:
    s = ctypes.string_at(ptr).decode()
    lib().org_free_string(ptr)
    return s


def _err() -> str:
    return _take_string(lib().org_last_error())


def _sha(path, n=16) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()[:n]


_BUILD = None


def deck_hash(decks) -> str:
    """Hash of a deck list's contents, in the order given (exp 196): two runs with the same hash played the same decks."""
    import hashlib
    h = hashlib.sha256()
    for d in decks:
        p = Path(d)
        h.update(p.name.encode() + b"\0")
        h.update(p.read_bytes() if p.exists() else b"<missing>")
        h.update(b"\0")
    return h.hexdigest()[:16]


def build_info(decks=None) -> dict:
    """What produced a result row (exp 196): the library file and its hash, the gorge-organic commit it was built from
    (from the library itself; "unknown" for libraries built before 196 or outside git, "+dirty" when the tree had edits)
    and, given the run's decks, the deck manifest's hash. Every match and training row carries it under "build"."""
    global _BUILD
    if _BUILD is None:
        b = {"lib": str(LIB), "lib_sha": _sha(LIB) if LIB.exists() else "missing", "gorge_commit": "unknown"}
        try:
            L = lib()
            if hasattr(L, "org_build_info"):
                info = json.loads(_take_string(L.org_build_info()))
                rev = info.get("revision") or "unknown"
                b["gorge_commit"] = rev[:10] + ("+dirty" if info.get("modified") else "")
                b["gorge_time"] = info.get("time", "")
        except SystemExit:
            raise
        except Exception as ex:  # an old or broken library still gets its hash recorded
            b["gorge_commit_error"] = str(ex)[:200]
        _BUILD = b
    out = dict(_BUILD)
    if decks is not None:
        out["decks_sha"] = deck_hash(decks)
        out["n_decks"] = len(decks)
    return out


OBS_KEYS = ["tok_f", "tok_i", "ntok", "glo_f", "glo_i", "opt_i", "opt_f", "nopt", "seat", "game", "active",
            "end_game", "end_code", "end_winner", "end_seat", "end_deal", "end_turns", "deal"]

END_NATURAL, END_DRAW, END_TRUNCATED = 1, 2, 3
OPP_SELF, OPP_RANDOM, OPP_HBOT = 0, 1, 2
OPP_NET = 3  # a .dzgw network (e.g. g011) through dirac/search; settings via Env(extra=...)


def _deal(d):
    """(a, b, seed, learner) or, exp 090/117, (a, b, seed, learner, open[, bottom_choice[, hand_seed[, redraw_seed]]]):
    open 1 keeps the learner's first seven, 2 takes one mulligan then keeps; bottom_choice >= 1 forces the
    (bottom_choice-1)-th unique hand card to the bottom on the first mulligan; exp 200: hand_seed / redraw_seed fix
    the learner's first seven / redrawn seven across luck replicates (liborganic-200)."""
    out = {"A": d[0], "B": d[1], "Seed": d[2], "Learner": d[3]}
    if len(d) > 4 and d[4]:
        out["Open"] = d[4]
    if len(d) > 5 and d[5]:
        out["BottomChoice"] = d[5]
    if len(d) > 6 and d[6]:  # exp 200 (liborganic-200+): the learner's first seven and play/draw from this seed
        out["HandSeed"] = d[6]
    if len(d) > 7 and d[7]:  # exp 200: the seven held at the first mulligan's bottoming from this seed
        out["RedrawSeed"] = d[7]
    return out


class Env:
    def __init__(self, decks, batch=256, tokens=96, options=128, seed=1, mulligans=2, opp=OPP_SELF,
                 max_decisions=4000, pairs=None, deals=None, workers=0, extra=None):
        cfg = {"decks": [str(d) for d in decks], "batch": batch, "tokens": tokens, "options": options, "seed": seed,
               "mulligans": mulligans, "opp": opp, "max_decisions": max_decisions, "workers": workers,
               "pairs": pairs or [], "cards_dir": CARDS, "deals": [_deal(d) for d in (deals or [])]}
        if os.environ.get("ORGANIC_SET"):  # exp 217: the card pool (fdn by default; fdnblb = FDN + BLB union)
            cfg["set"] = os.environ["ORGANIC_SET"]
        if os.environ.get("ORGANIC_PLCTR") == "1":  # exp 227: player tokens carry energy/poison/experience
            cfg["plctr"] = True
        cfg.update(extra or {})  # the OPP_NET seat: opp_net (.dzgw path), opp_sims (0: raw policy), opp_cpuct, opp_greedy
        if cfg.get("set", "fdn") != "fdn" and "cards_compat" not in cfg:  # exp 217: shared rows read as on fdn
            # MH3 pipeline: fdnblbmh3 extends fdnblb, whose BLB rows nets read as fdnblb exported them (lib mh3 only)
            cfg["cards_compat"] = {"fdnblbmh3": "fdn,fdnblb"}.get(cfg["set"], "fdn")
        self.set = cfg.get("set", "fdn")
        L = lib()
        self.h = L.org_new(json.dumps(cfg).encode())
        if not self.h:
            raise RuntimeError(_err())
        self.spec = json.loads(_take_string(L.org_spec(self.h)))
        d = self.spec["dims"]
        B, T, O = batch, tokens, options
        self.B, self.T, self.O = B, T, O
        self.buf = {
            "tok_f": np.zeros((B, T, d["tok_nf"]), np.float32), "tok_i": np.zeros((B, T, d["tok_ni"]), np.int32),
            "ntok": np.zeros(B, np.int32), "glo_f": np.zeros((B, d["glo_nf"]), np.float32),
            "glo_i": np.zeros((B, d["glo_ni"]), np.int32), "opt_i": np.zeros((B, O, d["opt_ni"]), np.int32),
            "opt_f": np.zeros((B, O, d["opt_nf"]), np.float32), "nopt": np.zeros(B, np.int32),
            "seat": np.zeros(B, np.int32), "game": np.zeros(B, np.int64), "active": np.zeros(B, np.int32),
            "end_game": np.zeros(B, np.int64), "end_code": np.zeros(B, np.int32), "end_winner": np.zeros(B, np.int32),
            "end_seat": np.zeros(B, np.int32), "end_deal": np.zeros(B, np.int32), "end_turns": np.zeros(B, np.int32), "deal": np.zeros(B, np.int32),
        }
        ptrs = (ctypes.c_void_p * len(OBS_KEYS))(*[self.buf[k].ctypes.data for k in OBS_KEYS])
        if L.org_bind(self.h, ptrs, len(OBS_KEYS)) != 0:
            raise RuntimeError(_err())
        # exp 099: the deciding seat's own deck list per row (pool card + 1, copies); filled unless own_deck_off
        if hasattr(L, "org_bind_deck") and "deck_k" in d:
            K = d["deck_k"]
            self.buf["deck_i"] = np.zeros((B, K), np.int32)
            self.buf["deck_n"] = np.zeros((B, K), np.float32)
            if L.org_bind_deck(self.h, self.buf["deck_i"].ctypes.data, self.buf["deck_n"].ctypes.data) != 0:
                raise RuntimeError(_err())
        self._actions = np.zeros(B, np.int32)

    def cards(self, raw=False) -> dict:
        """What a network reads about each card. raw: as this engine gives it, without the rows kept from exp 334's (card_rows.py)."""
        d = self.spec["dims"]
        n = d["cards"]
        out = {"card_f": np.zeros((n, d["card_nf"]), np.float32),
               "ab_i": np.zeros((n, d["max_ab"], d["ab_ni"]), np.int32),
               "ab_f": np.zeros((n, d["max_ab"], d["ab_nf"]), np.float32),
               "ins_i": np.zeros((n, d["max_ab"], d["max_ins"], d["ins_ni"]), np.int32),
               "ins_f": np.zeros((n, d["max_ab"], d["max_ins"], d["ins_nf"]), np.float32)}
        lib().org_cards(self.h, *[out[k].ctypes.data for k in ["card_f", "ab_i", "ab_f", "ins_i", "ins_f"]])
        if "fx_nf" in d and hasattr(lib(), "org_cards_x"):  # exp 227: extra rows, read only by card_x models
            out["card_xi"] = np.zeros((n, d["card_xni"]), np.int32)
            out["fx_i"] = np.zeros((n, d["max_ab"], d["fslots"], d["fx_ni"]), np.int32)
            out["fx_f"] = np.zeros((n, d["max_ab"], d["fslots"], d["fx_nf"]), np.float32)
            if lib().org_cards_x(self.h, *[out[k].ctypes.data for k in ["card_xi", "fx_i", "fx_f"]]) != 0:
                raise RuntimeError("org_cards_x failed")
        if "ins_code_ni" in d:  # exp 347: exact codes of effects that share an id above, read only by codes models
            out["ab_code"] = np.zeros((n, d["max_ab"], d["ab_code_ni"]), np.int32)
            out["ins_code"] = np.zeros((n, d["max_ab"], d["max_ins"], d["ins_code_ni"]), np.int32)
            out["tgt_code"] = np.zeros((n, d["max_ab"], d["tgt_code_ni"]), np.int32)
            L = lib()
            L.org_card_codes.argtypes = [ctypes.c_int64] + [ctypes.c_void_p] * 3
            if L.org_card_codes(self.h, *[out[k].ctypes.data for k in ["ab_code", "ins_code", "tgt_code"]]) != 0:
                raise RuntimeError("org_card_codes failed")
        if d.get("inputs3"):  # exp 271: what each step's C operand names (ORGANIC_INPUTS3=1 only)
            out["x2_i"] = np.zeros((d["x2_rows"], d["x2_ni"]), np.int32)
            out["x2_f"] = np.zeros((d["x2_rows"], d["x2_nf"]), np.float32)
            L = lib()
            L.org_cards_x2.argtypes = [ctypes.c_int64] + [ctypes.c_void_p] * 2
            if L.org_cards_x2(self.h, out["x2_i"].ctypes.data, out["x2_f"].ctypes.data) != 0:
                raise RuntimeError("org_cards_x2 failed")
        if not raw and self.set == "fdnblbmh3":
            import card_rows
            card_rows.restore(self.set, self.spec["names"], out)
        return out

    def reset(self) -> dict:
        if lib().org_reset(self.h) != 0:
            raise RuntimeError(_err())
        return self.buf

    def step(self, actions) -> dict:
        self._actions[:] = actions
        if lib().org_step(self.h, self._actions.ctypes.data) != 0:
            raise RuntimeError(_err())
        return self.buf

    def open_log(self) -> list:
        """Exp 090 (extra open_log): the logged openings of games ended since the last call (deal, seat, on_play,
        open, hand, value, f, mulls, bottom, net_mull)."""
        return json.loads(_take_string(lib().org_open_log(self.h))) or []

    def luck_log(self) -> list:
        """Exp 168 (extra luck_net): luck records of games ended since the last call (deal, game, luck for seat 0,
        open, terms, steps, known, evals, decided)."""
        return json.loads(_take_string(lib().org_luck_log(self.h))) or []

    def stats(self) -> dict:
        return json.loads(_take_string(lib().org_stats(self.h)))

    def lockstep(self) -> dict | None:
        """Exp 282: search-mode lockstep timing totals (SettleNs, SlotRunNs, Rounds, Resumed, Slots, GoMaxProcs), or
        None for a library built before 282."""
        L = lib()
        if not hasattr(L, "org_lockstep"):
            return None
        L.org_lockstep.restype = ctypes.c_void_p
        L.org_lockstep.argtypes = [ctypes.c_int64]
        return json.loads(_take_string(L.org_lockstep(self.h)))

    # Search mode (extra={"search": True, "sims": N, ...}; Go search.go): the env asks for evaluations instead of
    # actions. After search_reset/search_step, every active row is a position for model sbuf["model"][i]; write its
    # option logits into sbuf["logits"][i, :nopt] and its value (tanh, for the row's deciding seat) into
    # sbuf["value"][i], then call search_step. A step with no active row and no game end means every deal is done.
    def bind_search(self):
        B, O = self.B, self.O
        self.sbuf = {"model": np.zeros(B, np.int32), "logits": np.zeros((B, O), np.float32), "value": np.zeros(B, np.float32)}
        if lib().org_bind_search(self.h, *[self.sbuf[k].ctypes.data for k in ("model", "logits", "value")]) != 0:
            raise RuntimeError(_err())

    # Exp 331: k search steps in one call, for raw recorded self-play whose every move a Go network answers.
    ROUND_KEYS = ("tok_f", "tok_i", "opt_i", "opt_f", "tgt", "glo_f", "glo_i", "game", "seat", "ntok", "nopt", "act",
                  "logp", "value", "rec", "rootq", "deck_i", "deck_n")  # Go's org_take_rounds reads them in this order

    def search_rounds(self, k: int):
        """What k search_step() calls would hand out: (rows, ends). rows: the record rows as train_a4.Collector stores
        them, in the same order (by step, then by slot), None when there are none; ends: (game, winner, code, turns)
        arrays of the games that ended. The slots play their k decisions without waiting for each other."""
        L, n = lib(), (ctypes.c_int64 * 4)()
        if not hasattr(L, "org_step_rounds"):
            raise RuntimeError(f"{LIB} predates org_step_rounds (exp 331): rebuild the library")
        L.org_step_rounds.argtypes = [ctypes.c_int64, ctypes.c_int, ctypes.c_void_p]
        L.org_take_rounds.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p]
        if L.org_step_rounds(self.h, k, n) != 0:
            raise RuntimeError(_err())
        a, eg, e3, ptrs = self._round_arrays(*n)
        if L.org_take_rounds(self.h, n, ptrs) != 0:
            raise RuntimeError(_err())
        return (a if n[0] else None), (eg, *e3)

    def _round_arrays(self, r, t, o, x):
        """Arrays for org_take_rounds / org_take_ask, sized by their counts."""
        d = self.spec["dims"]
        a = {"tok_f": np.empty((t, d["tok_nf"]), np.float16), "tok_i": np.empty((t, d["tok_ni"]), np.int16),
             "opt_i": np.empty((o, d["opt_ni"]), np.int16), "opt_f": np.empty((o, d["opt_nf"]), np.float16),
             "tgt": np.empty(o, np.float16), "glo_f": np.empty((r, d["glo_nf"]), np.float32),
             "glo_i": np.empty((r, d["glo_ni"]), np.int16), "game": np.empty(r, np.int64), "seat": np.empty(r, np.int8),
             "ntok": np.empty(r, np.int16), "nopt": np.empty(r, np.int16), "act": np.empty(r, np.int16),
             "logp": np.empty(r, np.float32), "value": np.empty(r, np.float32), "rec": np.empty(r, np.int8),
             "rootq": np.empty(r, np.float32), "deck_i": np.empty((r, d["deck_k"]), np.int16),
             "deck_n": np.empty((r, d["deck_k"]), np.int8)}
        eg, e3 = np.empty(x, np.int64), np.empty((3, x), np.int32)
        ptrs = (ctypes.c_void_p * 20)(*[a[key].ctypes.data for key in self.ROUND_KEYS], eg.ctypes.data, e3.ctypes.data)
        return a, eg, e3, ptrs

    # Exp 368 (extra={"ask": True, ...}; Go ask368.go): raw recorded self-play whose questions the caller answers in
    # batches, for a model with no Go network. bind_ask() after bind_record_act(), then search_reset(), then step_ask().
    ASK_KEYS = ("slot", "model", "ntok", "nopt", "tok_f", "tok_i", "glo_f", "glo_i", "opt_i", "opt_f", "deck_i", "deck_n",
                "logits", "value")  # Go's org_bind_ask reads them in this order

    def bind_ask(self):
        L, B, T, O, d = lib(), self.B, self.T, self.O, self.spec["dims"]
        if not hasattr(L, "org_step_ask"):
            raise RuntimeError(f"{LIB} predates org_step_ask (exp 368): rebuild the library")
        i4, f4 = np.int32, np.float32
        self.abuf = {"slot": np.zeros(B, i4), "model": np.zeros(B, i4), "ntok": np.zeros(B, i4), "nopt": np.zeros(B, i4),
                     "tok_f": np.zeros(B * T * d["tok_nf"], f4), "tok_i": np.zeros(B * T * d["tok_ni"], i4),
                     "glo_f": np.zeros((B, d["glo_nf"]), f4), "glo_i": np.zeros((B, d["glo_ni"]), i4),
                     "opt_i": np.zeros(B * O * d["opt_ni"], i4), "opt_f": np.zeros(B * O * d["opt_nf"], f4),
                     "deck_i": np.zeros((B, d["deck_k"]), i4), "deck_n": np.zeros((B, d["deck_k"]), f4),
                     "logits": np.zeros(B * O, f4), "value": np.zeros(B, f4)}
        ptrs = (ctypes.c_void_p * len(self.ASK_KEYS))(*[self.abuf[k].ctypes.data for k in self.ASK_KEYS])
        L.org_bind_ask.argtypes = [ctypes.c_int64, ctypes.c_void_p]
        L.org_step_ask.argtypes = [ctypes.c_int64, ctypes.c_int, ctypes.c_void_p]
        L.org_take_ask_count.argtypes = [ctypes.c_int64, ctypes.c_void_p]
        L.org_take_ask.argtypes = [ctypes.c_int64, ctypes.c_void_p, ctypes.c_void_p]
        if L.org_bind_ask(self.h, ptrs) != 0:
            raise RuntimeError(_err())
        self._ask_n = self._ask_o = 0

    def step_ask(self, min_wait: int = 0):
        """Hand in the answers to the last batch (ask_answer), wake those games, and wait until min_wait positions want
        an answer (0: until no game is playing). Returns the waiting positions as views of the bound arrays, trimmed to
        the longest token and option list (the keys model.forward reads, plus "model"), or None when every deal is
        played. The views are overwritten by the next call."""
        n3 = (ctypes.c_int64 * 3)()
        if lib().org_step_ask(self.h, min_wait, n3) != 0:
            raise RuntimeError(_err())
        n, t, o = n3
        self._ask_n, self._ask_o = n, o
        if n == 0:
            return None
        a, d = self.abuf, self.spec["dims"]
        return {"tok_f": a["tok_f"][:n * t * d["tok_nf"]].reshape(n, t, -1), "tok_i": a["tok_i"][:n * t * d["tok_ni"]].reshape(n, t, -1),
                "ntok": a["ntok"][:n], "glo_f": a["glo_f"][:n], "glo_i": a["glo_i"][:n],
                "opt_i": a["opt_i"][:n * o * d["opt_ni"]].reshape(n, o, -1), "opt_f": a["opt_f"][:n * o * d["opt_nf"]].reshape(n, o, -1),
                "nopt": a["nopt"][:n], "deck_i": a["deck_i"][:n], "deck_n": a["deck_n"][:n], "model": a["model"][:n]}

    def ask_answer(self, logits, value):
        """The answers to step_ask's batch: logits [n, O'] (O' >= the batch's option width; entries past a row's nopt are
        ignored, the others must be finite) and value [n]."""
        n, o = self._ask_n, self._ask_o
        self.abuf["logits"][:n * o].reshape(n, o)[:] = logits[:, :o]
        self.abuf["value"][:n] = value

    def take_ask(self):
        """The record rows and game ends logged since the last call, as search_rounds() returns them (rows slot by slot)."""
        L, n = lib(), (ctypes.c_int64 * 4)()
        if L.org_take_ask_count(self.h, n) != 0:
            raise RuntimeError(_err())
        a, eg, e3, ptrs = self._round_arrays(*n)
        if L.org_take_ask(self.h, n, ptrs) != 0:
            raise RuntimeError(_err())
        return (a if n[0] else None), (eg, *e3)

    # Record mode (extra={"record": True, ...}; Go Config.Record): after a step, a row with rbuf["record"][i] > 0 is one
    # of the game's real decisions (not an evaluation request): 1 with rbuf["target"][i, :nopt] the search's root visit
    # share, 2 with no policy target. Bind after bind_search.
    def bind_record(self):
        B, O = self.B, self.O
        self.rbuf = {"record": np.zeros(B, np.int32), "target": np.zeros((B, O), np.float32), "rootq": np.zeros(B, np.float32)}
        if lib().org_bind_record(self.h, *[self.rbuf[k].ctypes.data for k in ("record", "target", "rootq")]) != 0:
            raise RuntimeError(_err())

    def bind_record_act(self):
        """a4 training rows (exp 074; after bind_record): each record row also carries the move taken (rbuf["act"],
        an encoded option index), its log-probability under the model that chose it (rbuf["logp"]; 0 when searched)
        and the model's value there (rbuf["val"]). Record 1 rows are searched by play-outs: rbuf["target"] holds
        p·exp(Q/tau) over the candidates and -1 on other options, rbuf["rootq"] the Q of the move played in [0, 1].
        Only model 0's seats record, and only decisions with two or more options."""
        B = self.B
        self.rbuf.update(act=np.zeros(B, np.int32), logp=np.zeros(B, np.float32), val=np.zeros(B, np.float32))
        if lib().org_bind_record_act(self.h, *[self.rbuf[k].ctypes.data for k in ("act", "logp", "val")]) != 0:
            raise RuntimeError(_err())

    def bind_record_q(self):
        """Search data for offline training (exp 085; after bind_record_act): per encoded option of a record row,
        rbuf["logpi"] the model's log-probability (every record row), rbuf["candq"] the mean play-out score in [0, 1]
        and rbuf["candn"] the play-out count of each candidate the search tried (Record 1 rows; -1 / 0 elsewhere)."""
        if not hasattr(lib(), "org_bind_record_q"):
            raise RuntimeError(f"{LIB} predates org_bind_record_q (exp 085): rebuild the library")
        B, O = self.B, self.O
        self.rbuf.update(logpi=np.zeros((B, O), np.float32), candq=np.zeros((B, O), np.float32),
                         candn=np.zeros((B, O), np.int32))
        if lib().org_bind_record_q(self.h, *[self.rbuf[k].ctypes.data for k in ("logpi", "candq", "candn")]) != 0:
            raise RuntimeError(_err())

    def bind_record_after(self, F: int):
        """Exp 203 (after bind_record_q; extra after_k): per encoded option of a searched record row, rbuf["after"]
        [B, O, F] (F = 2d+3 for the learner's Go network): what the network sees one decision after each tried move,
        averaged over after_k re-dealt worlds: its value-head input (2d), the value for the deciding seat in [0, 1]
        (-1: not tried), the share of worlds where the opponent decides next and the share where the game ended."""
        if not hasattr(lib(), "org_bind_record_after"):
            raise RuntimeError(f"{LIB} predates org_bind_record_after (exp 203): rebuild the library")
        B, O = self.B, self.O
        self.rbuf["after"] = np.zeros((B, O, F), np.float32)
        if lib().org_bind_record_after(self.h, self.rbuf["after"].ctypes.data, F) != 0:
            raise RuntimeError(_err())

    A275_META = 4  # after275.go block: opt, flip, ended, result, then ntok, glo_f, glo_i, deck_i, deck_n, tok_f, tok_i
    DECK_K = 64

    def bind_record_after275(self, games: int):
        """Exp 275 (after bind_record_q): per game slot (rows 0 .. games-1, where record rows live), two blocks
        rbuf["a275"][g, k] describing the position after a searched row's k-th best candidate (by play-out mean) on one
        shared re-dealt world, run to the next decision with 2+ options: see unpack_a275()."""
        if not hasattr(lib(), "org_bind_record_after275"):
            raise RuntimeError(f"{LIB} predates org_bind_record_after275 (exp 275): rebuild the library")
        T = self.T
        F = self.A275_META + 1 + self._d275["glo_nf"] + self._d275["glo_ni"] + 2 * self.DECK_K + \
            T * self._d275["tok_nf"] + T * self._d275["tok_ni"]
        self.rbuf["a275"] = np.zeros((games, 2, F), np.float32)
        if lib().org_bind_record_after275(self.h, self.rbuf["a275"].ctypes.data, F) != 0:
            raise RuntimeError(_err())
        return F

    @property
    def _d275(self):
        return self.spec["dims"]

    def unpack_a275(self, blk: np.ndarray) -> dict:
        """Split after275 blocks [..., F] into named arrays (opt, flip, ended, result, ntok, glo_f, glo_i, tok_f [.., T,
        nf], tok_i [.., T, ni]); deck arrays are dropped (a7 reads no own deck)."""
        T, nf, ni = self.T, self._d275["tok_nf"], self._d275["tok_ni"]
        gf, gi = self._d275["glo_nf"], self._d275["glo_ni"]
        o = self.A275_META
        out = {"opt": blk[..., 0].astype(np.int16), "flip": blk[..., 1].astype(np.int8),
               "ended": blk[..., 2].astype(np.int8), "result": blk[..., 3].copy(), "ntok": blk[..., o].astype(np.int16)}
        o += 1
        out["glo_f"] = blk[..., o:o + gf].copy(); o += gf
        out["glo_i"] = blk[..., o:o + gi].astype(np.int16); o += gi
        o += 2 * self.DECK_K
        out["tok_f"] = blk[..., o:o + T * nf].reshape(blk.shape[:-1] + (T, nf)); o += T * nf
        out["tok_i"] = blk[..., o:o + T * ni].reshape(blk.shape[:-1] + (T, ni)).astype(np.int16)
        return out

    PEEK_HAND, PEEK_SEEN, PEEK_LIB = 16, 64, 3

    def bind_peek(self):
        """Training-only targets (exp 056): per real decision row, the opponent's deck index, real hand and seen cards
        (pool card + 1, 0 = empty). Never model input: bind before reset; read self.pbuf beside each observation."""
        B = self.B
        self.pbuf = {"opp_deck": np.zeros(B, np.int32), "opp_hand": np.zeros((B, self.PEEK_HAND), np.int32),
                     "opp_seen": np.zeros((B, self.PEEK_SEEN), np.int32)}
        if lib().org_bind_peek(self.h, *[self.pbuf[k].ctypes.data for k in ("opp_deck", "opp_hand", "opp_seen")]) != 0:
            raise RuntimeError(_err())

    def bind_peek_lib(self):
        """Exp 272 (after bind_peek): per real decision row, the top PEEK_LIB cards of the decider's own library and of
        the opponent's (pbuf["own_lib"] / pbuf["opp_lib"], top first, pool card + 1, 0 = empty). Hidden from both seats:
        inputs of the training-only critic V_priv only, never of the model."""
        if not hasattr(lib(), "org_bind_peek_lib"):
            raise RuntimeError(f"{LIB} has no top-library peek (exp 272: gorge claude/272)")
        B = self.B
        self.pbuf["own_lib"] = np.zeros((B, self.PEEK_LIB), np.int32)
        self.pbuf["opp_lib"] = np.zeros((B, self.PEEK_LIB), np.int32)
        if lib().org_bind_peek_lib(self.h, self.pbuf["own_lib"].ctypes.data, self.pbuf["opp_lib"].ctypes.data) != 0:
            raise RuntimeError(_err())

    def pool_colours(self, n_pool: int) -> np.ndarray:
        """Belief colours (bits WUBRG) per pool card + 1, as dirac's closed list reads them."""
        out = np.zeros(n_pool + 1, np.int32)
        if lib().org_pool_colours(self.h, out.ctypes.data, len(out)) != 0:
            raise RuntimeError(_err())
        return out

    def search_flush(self):
        """Forget cached model answers (after the caller's model changed)."""
        lib().org_search_flush(self.h)

    def set_go_net(self, model_id: int, path: str = ""):
        """Answer model_id's rows with the Go forward pass of an .orgw export (organic/export_go.py), or with the
        caller again for "". Call between steps after the model changed; it also forgets cached answers (069)."""
        if lib().org_set_go_net(self.h, model_id, str(path).encode()) != 0:
            raise RuntimeError(_err())

    def search_reset(self) -> dict:
        if lib().org_search_reset(self.h) != 0:
            raise RuntimeError(_err())
        return self.buf

    def search_step(self) -> dict:
        if lib().org_search_step(self.h) != 0:
            raise RuntimeError(_err())
        return self.buf

    def close(self):
        if self.h:
            lib().org_free(self.h)
            self.h = 0

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def sample_decks(n=None):
    files = sorted(SAMPLE_DECKS.glob("*.json"))
    return files if n is None else files[:n]


def run_decks(cfg: dict, keep_sealed: bool = False):
    """A run's evaluation decks and deck pairs: a deck-pool run's held-out decks with random pairs (None), else its
    decks with every ordered pair. Exp 280: a deck-pool run's list leaves out the sealed crowning decks
    (organic/sealed.py) unless keep_sealed (the crowning ladder, whose deals stay as before) or ORGANIC_SEALED=include."""
    if cfg.get("deck_pool"):
        ev = [Path(d) for d in cfg["eval_decks"]]
        if keep_sealed:
            return ev, None
        import sealed
        return sealed.drop(ev), None
    decks = [Path(d) for d in cfg["decks"]]
    return decks, [[i, j] for i in range(len(decks)) for j in range(len(decks))]
