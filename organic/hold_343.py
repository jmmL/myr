"""Exp 343: settings for the instant-timing replays (the probe itself is organic/patches/343-hold-instants.patch).

  python3 organic/hold_343.py cfg --set fdn|mh3 --root FOLDER --out cfg.json   # today's bot on both seats, held-out decks
  python3 organic/hold_343.py read ROWS.jsonl ... --out result.json            # the pre-set reading (report, section 2)

FOLDER holds draft-zero/data, organic/runs and gorge-organic/.cards as in a match package."""
import argparse
import json
import sys
from pathlib import Path

DROP = {"Party Thrasher", "Archway of Innovation", "Cursed Mirror", "Reiterating Bolt"}   # exp 294, as search_248.py


def cfg(a):
    R = a.root.resolve()
    pool = R / "draft-zero/data" / {"fdn": "gorge", "mh3": "gorge-mh3"}[a.set] / "pool.tsv"
    head, *rows = pool.read_text().splitlines()
    rows = [r.split("\t") for r in rows]
    decks = [str(pool.parent / "decks" / f"{r[0]}.json") for r in rows if r[1] == "eval"]
    two = {   # one value for each model; only model 1 plays
        "fdn": dict(net="organic/runs/305-crown-206/final/net.orgw", open="organic/runs/305-crown-206/final/open_rule_23bb195e9fd2.json", worlds=56),
        "mh3": dict(net="organic/runs/301-mh3-joint-more/K2/final.orgw",
                    open="organic/runs/313-mh3-opening/mh3-k2/open_rule_3950f871bf45.json", worlds=64)}[a.set]
    pair = lambda f: [str(R / f)] * 2
    c = {"decks": decks, "batch": 2, "tokens": 96, "options": 128, "seed": 1, "mulligans": 2, "opp": 0, "max_decisions": 4000,
         "workers": 1, "cards_dir": str(R / "gorge-organic/.cards"), "search": True, "deal_rng": True, "playout_rows": 1,
         "go_net": pair(two["net"]), "open_rule": pair(two["open"]), "bottom_rule": pair("organic/runs/200-mulligan/bottom_fit/bottom_rule.json"),
         "playout": two["worlds"], "opp_playout": two["worlds"], "playout_turns": 2, "playout_depth": 40, "playout_cap": 16,
         "playout_stop_step": 8, "playout_look_tau": [0.03, 0.03], "playout_look_k": 1, "playout_cache_mb": 4, "look_cache_mb": 4,
         "go_threads": 1, "opp_belief": 28366, "opp_playout_turns": 2, "opp_playout_depth": 40}
    for k, v in (("playout_tau", 0.0067), ("playout_stop_z", 2.0), ("playout_stop_eq", 0.005)):
        c[k] = c[f"opp_{k}"] = v
    if a.set == "fdn":   # a10 (organic/bots/a10.json, search_settings_fdn)
        c.update(opp_belief_pool=str(pool), look_ext=[True, True], look_ext_combat_cap=4,
                 look_ext_rule={"priority": 0.95, "attackers": 0.95, "blockers": 0.95, "target": 0.95, "modes": 0, "choose": 0.95, "trig-order": 0},
                 playout_drop_z=[2, 2], playout_max_asks=[10000, 10000], unbiased_deal=True, opp_unbiased_deal=True, cache_key128=True)
    else:   # K2 (organic/match_sets.py config)
        keep = [r for r in rows if r[1] == "train" and not DROP & {
            x["name"] for x in json.loads((pool.parent / "decks" / f"{r[0]}.json").read_text())["cards"]}]
        b = a.out.resolve().parent / "belief"
        b.mkdir(exist_ok=True)
        (b / "pool.tsv").write_text("\n".join([head] + ["\t".join(r) for r in keep]) + "\n")
        if not (b / "decks").exists():
            (b / "decks").symlink_to(pool.parent / "decks")
        c.update(set="fdnblbmh3", plctr=True, cards_compat="fdn,fdnblb", opp_belief_pools=[str(b / "pool.tsv"), str(R / "draft-zero/data/gorge/pool.tsv")],
                 stall_skip=True, unbiased_deal=True, opp_unbiased_deal=True, seen_worlds=True, opp_seen_worlds=True)
    a.out.write_text(json.dumps(c))
    print(a.set, len(decks), "decks", a.out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="do", required=True)
    q = sub.add_parser("cfg")
    q.add_argument("--set", choices=("fdn", "mh3"), required=True)
    q.add_argument("--root", type=Path, required=True)
    q.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    cfg(a)
