"""Play-out search stop rule defaults (exp 126; the default for evals and search data since
2026-12-13).

A searched move plays its dealt worlds in rounds of STEP and stops once the leading move is ahead of every rival by
more than Z paired standard errors, or every remaining rival is confidently within ±EQ win chance of it (about equal:
the leader by log p + Q/tau stands). Offline on 50,970 a5 + 144 decisions this used ~10% of the play-outs at the
full search's strength (126); a game match confirmed the Z-only rule (0.4925 +- 0.008 vs the full 144). The --playout
count becomes a cap. Pass --stop-z 0 for the full search (e.g. to reproduce results before 2026-12-13).
"""
import os
from pathlib import Path

Z, EQ, STEP = 2.0, 0.005, 8
TAG = b"playout_stop_eq"  # the Config JSON tag; present in every library built since gorge-organic 6a5370a2b9


def add_args(ap, opp=False):
    ap.add_argument("--stop-z", type=float, default=Z, help="exp 126 stop rule: stop a move's play-outs once the "
                    "leader is clear by this many paired standard errors (0: full search)")
    ap.add_argument("--stop-eq", type=float, default=EQ, help="exp 126: also stop when rivals are confidently within "
                    "this win chance of the leader (0: off)")
    ap.add_argument("--stop-step", type=int, default=STEP, help="exp 126: worlds per round for the stop rule")
    if opp:
        ap.add_argument("--opp-stop-z", type=float, default=Z, help="the stop rule for model 1's play-out seat")
        ap.add_argument("--opp-stop-eq", type=float, default=EQ)


def config(a, opp=False):
    """Config keys for the stop rule, after checking the loaded library knows them."""
    zs = [a.stop_z] + ([a.opp_stop_z] if opp else [])
    if not any(zs):
        return {}
    lib = Path(os.environ.get("ORGANIC_LIB", Path(__file__).with_name("liborganic.dylib")))
    if TAG not in lib.read_bytes():
        raise SystemExit(f"{lib} predates the play-out stop rule (exp 126), so it would silently run the full "
                         "search: build a newer library (gorge-organic >= 6a5370a2b9, e.g. organic/liborganic-126.dylib)"
                         " or pass --stop-z 0" + (" --opp-stop-z 0" if opp else "") + " for the full search")
    c = {"playout_stop_z": a.stop_z, "playout_stop_eq": a.stop_eq, "playout_stop_step": a.stop_step}
    if opp:
        c.update({"opp_playout_stop_z": a.opp_stop_z, "opp_playout_stop_eq": a.opp_stop_eq})
    return c
