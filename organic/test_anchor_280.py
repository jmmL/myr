"""Exp 280 checks that need no library or games: anchor settings equal 162's, a8's seat equals the crown file,
deals equal the other ladders', chunk de-duplication, sealed-deck filtering.  python -m pytest organic/test_anchor_280.py"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import anchor_280 as m  # noqa: E402
import anchor_ladder as old  # noqa: E402
import ladder_246  # noqa: E402
import sealed  # noqa: E402


def _flags(args):
    out, i = {}, 0
    while i < len(args):
        out[args[i]] = args[i + 1]
        i += 2
    return out


def test_a3_matches_162():
    f = _flags(old.ANCHORS["a3"]["args"] + old.SEARCH + old.CHEAP)
    c = m.ANCHORS["a3"]["cfg"]
    assert f["--vs"] == "playout" and m.ANCHORS["a3"]["net"] == f["--opp-go"]
    assert c["opp_playout"] == int(f["--opp-playout"])
    assert c["opp_playout_tau"] == float(f["--tau"])  # 162 gave no --opp-tau: model 1 used --tau
    assert (c["opp_playout_turns"], c["opp_playout_depth"]) == (int(f["--opp-turns"]), int(f["--opp-depth"]))
    assert (c["opp_playout_stop_z"], c["opp_playout_stop_eq"]) == (float(f["--opp-stop-z"]), float(f["--opp-stop-eq"]))
    # shared Env settings: the a8 seat uses the same values
    assert m.A8["playout_rows"] == int(f["--rows"]) and m.A8["playout_cap"] == int(f["--cap"])
    assert m.A8["playout_stop_step"] == int(f["--stop-step"])


def test_g011_matches_162():
    f = _flags(old.ANCHORS["g011"]["args"])
    assert f["--vs"] == "g011" and m.ANCHORS["g011"]["cfg"]["opp_sims"] == int(f["--g011-sims"])
    assert m.ANCHORS["g011"]["cfg"]["opp_cpuct"] == 0.5 and m.ANCHORS["g011"]["cfg"]["opp_async"]  # playout_eval's
    assert m.ANCHORS["g011"]["net"] == "runs/gym/baseline-3h/gens/g011/model.dzgw"


def test_a8_seat_from_crown():
    crown = json.loads(m.CROWN.read_text())
    lib = b" ".join(k.encode() for k in crown)
    s = m.a8_seat(lib)
    assert s["open_rule"] == list(reversed(crown["open_rule"])) and s["open_rule"][1] == ""
    assert s["playout_look_tau"] == [0.03, 0.0] and s["playout_look_k"] == 1
    assert s.get("playout_cache_mb") == crown.get("playout_cache_mb")
    assert "playout_cache_mb" not in m.a8_seat(lib.replace(b"playout_cache_mb", b"x"))  # lib 214: left out
    assert crown["opp_playout"] == m.A8["playout"] == 64 and m.A8["playout_tau"] == 0.0067


def test_deals_match_ladders():
    assert m.paired_deals(20, 500, m.SEED) == ladder_246.paired_deals(20, 500, m.SEED)


def test_dedupe_by_pair(tmp_path):
    def rec(c0, scores):
        return json.dumps({"anchor": "a3", "seed": m.SEED, "chunk_from": c0, "n": len(scores), "pair_scores": scores,
                           "wall_s": 1, "cpu_s": 1, "po_ms_per_decision": 1})
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "a3_0_5.jsonl").write_text(rec(0, [1, 1, 1, 1, 1]) + "\n" + rec(5, [0, 0, 0, 0, 0]) + "\n")
    (tmp_path / "a" / "a3_0_20.jsonl").write_text(rec(0, [1] * 5 + [0] * 5) + "\n" + rec(10, [0.5] * 10) + "\n")
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "a3_0_20.jsonl").write_text(rec(10, [0.5] * 10) + "\n")  # the same chunk copied twice
    r = m.result(str(tmp_path), "a3")
    assert r["pairs"] == 20 and r["breakdown"] == [5, 10, 5] and r["missing"][:1] == [20]


def test_sealed_filter(tmp_path, monkeypatch):
    man = tmp_path / "crown_decks.tsv"
    man.write_text('# {}\ndeck\tmain_colors\tmax_overlap\nB\tWU\t0.5\n')
    monkeypatch.setattr(sealed, "MANIFEST", man)
    decks = [Path(f"/x/{n}.json") for n in "ABC"]
    assert [d.stem for d in sealed.drop(decks)] == ["A", "C"]
    assert [d.stem for d in sealed.only(decks)] == ["B"]
    monkeypatch.setenv("ORGANIC_SEALED", "include")
    assert len(sealed.drop(decks)) == 3
