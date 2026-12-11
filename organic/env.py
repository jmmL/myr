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

ROOT = Path(__file__).resolve().parents[1]
_LIB_EXT = ".dylib" if sys.platform == "darwin" else ".so"
LIB = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name(f"liborganic{_LIB_EXT}")))


def _default_cards() -> str:
    if env := os.environ.get("GORGE_CARDS"):
        return env
    for cand in (ROOT / ".cards", ROOT.parent / "gorge/.cards", ROOT / ".cards"):
        if cand.exists():
            return str(cand)
    return str(ROOT / ".cards")


def default_deck_pool() -> Path:
    if env := os.environ.get("MYR_DECK_POOL"):
        return Path(env)
    for cand in (ROOT / "data/fdn/pool.tsv", ROOT / "data/fdn/pool.tsv"):
        if cand.exists():
            return cand
    return ROOT / "data/fdn/pool.tsv"


CARDS = _default_cards()
SAMPLE_DECKS = ROOT / "play/decks-aline"

_lib = None


def lib():
    global _lib
    if _lib is None:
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
        if hasattr(L, "org_set_go_net"):  # 069: libraries built before it lack the call
            L.org_set_go_net.argtypes = [ctypes.c_int64, ctypes.c_int, ctypes.c_char_p]
        _lib = L
    return _lib


def _take_string(ptr) -> str:
    s = ctypes.string_at(ptr).decode()
    lib().org_free_string(ptr)
    return s


def _err() -> str:
    return _take_string(lib().org_last_error())


OBS_KEYS = ["tok_f", "tok_i", "ntok", "glo_f", "glo_i", "opt_i", "opt_f", "nopt", "seat", "game", "active",
            "end_game", "end_code", "end_winner", "end_seat", "end_deal", "end_turns", "deal"]

END_NATURAL, END_DRAW, END_TRUNCATED = 1, 2, 3
OPP_SELF, OPP_RANDOM, OPP_HBOT = 0, 1, 2
OPP_NET = 3  # a .dzgw network (e.g. g011) through dirac/search; settings via Env(extra=...)


class Env:
    def __init__(self, decks, batch=256, tokens=96, options=128, seed=1, mulligans=2, opp=OPP_SELF,
                 max_decisions=4000, pairs=None, deals=None, workers=0, extra=None):
        cfg = {"decks": [str(d) for d in decks], "batch": batch, "tokens": tokens, "options": options, "seed": seed,
               "mulligans": mulligans, "opp": opp, "max_decisions": max_decisions, "workers": workers,
               "pairs": pairs or [], "cards_dir": CARDS, "deals": [{"A": a, "B": b, "Seed": s, "Learner": l} for a, b, s, l in (deals or [])]}
        cfg.update(extra or {})  # the OPP_NET seat: opp_net (.dzgw path), opp_sims (0: raw policy), opp_cpuct, opp_greedy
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
        self._actions = np.zeros(B, np.int32)

    def cards(self) -> dict:
        d = self.spec["dims"]
        n = d["cards"]
        out = {"card_f": np.zeros((n, d["card_nf"]), np.float32),
               "ab_i": np.zeros((n, d["max_ab"], d["ab_ni"]), np.int32),
               "ab_f": np.zeros((n, d["max_ab"], d["ab_nf"]), np.float32),
               "ins_i": np.zeros((n, d["max_ab"], d["max_ins"], d["ins_ni"]), np.int32),
               "ins_f": np.zeros((n, d["max_ab"], d["max_ins"], d["ins_nf"]), np.float32)}
        lib().org_cards(self.h, *[out[k].ctypes.data for k in ["card_f", "ab_i", "ab_f", "ins_i", "ins_f"]])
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

    def stats(self) -> dict:
        return json.loads(_take_string(lib().org_stats(self.h)))

    # Search mode (extra={"search": True, "sims": N, ...}; Go search.go): the env asks for evaluations instead of
    # actions. After search_reset/search_step, every active row is a position for model sbuf["model"][i]; write its
    # option logits into sbuf["logits"][i, :nopt] and its value (tanh, for the row's deciding seat) into
    # sbuf["value"][i], then call search_step. A step with no active row and no game end means every deal is done.
    def bind_search(self):
        B, O = self.B, self.O
        self.sbuf = {"model": np.zeros(B, np.int32), "logits": np.zeros((B, O), np.float32), "value": np.zeros(B, np.float32)}
        if lib().org_bind_search(self.h, *[self.sbuf[k].ctypes.data for k in ("model", "logits", "value")]) != 0:
            raise RuntimeError(_err())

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

    PEEK_HAND, PEEK_SEEN = 16, 64

    def bind_peek(self):
        """Training-only targets (exp 056): per real decision row, the opponent's deck index, real hand and seen cards
        (pool card + 1, 0 = empty). Never model input: bind before reset; read self.pbuf beside each observation."""
        B = self.B
        self.pbuf = {"opp_deck": np.zeros(B, np.int32), "opp_hand": np.zeros((B, self.PEEK_HAND), np.int32),
                     "opp_seen": np.zeros((B, self.PEEK_SEEN), np.int32)}
        if lib().org_bind_peek(self.h, *[self.pbuf[k].ctypes.data for k in ("opp_deck", "opp_hand", "opp_seen")]) != 0:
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


def run_decks(cfg: dict):
    """A run's evaluation decks and deck pairs: a deck-pool run's held-out decks with random pairs (None), else its
    decks with every ordered pair."""
    if cfg.get("deck_pool"):
        return [Path(d) for d in cfg["eval_decks"]], None
    decks = [Path(d) for d in cfg["decks"]]
    return decks, [[i, j] for i in range(len(decks)) for j in range(len(decks))]
