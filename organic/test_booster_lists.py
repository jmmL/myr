"""The lists in organic/boosters and their pack odds agree (no network, no engine)."""
import gzip
import json

import booster_lists as B


def test_lists_match_their_odds():
    for s in B.SETS:
        cards = set(B.read_list(B.BOOSTERS / f"{s}.tsv"))
        odds = json.loads(gzip.decompress((B.BOOSTERS / "odds" / f"{s}.json.gz").read_bytes()))
        assert set(odds["boosters"]) == set(B.SETS[s]) and odds["commit"] == B.SEALED_REV
        held = set()
        for b in odds["boosters"].values():
            for layout in b["layouts"]:
                assert set(layout["sheets"]) <= set(b["sheets"])
            for sheet in b["sheets"].values():
                assert sheet["total_weight"] == sum(c[4] for c in sheet["cards"])
                held |= {c[0] for c in sheet["cards"]}
        assert held <= cards and cards - held <= set(B.BASICS), s
