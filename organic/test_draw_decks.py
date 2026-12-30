"""draw_decks.py on a made-up list."""
import gzip
import json
import tempfile
from pathlib import Path

import draw_decks as d

with tempfile.TemporaryDirectory() as t:                                
    t = Path(t)
    with gzip.open(t / "p.tsv.gz", "wt") as f:
        f.write("deck\tsplit\tcolors\tmain_colors\tsize\tcards\told_eval\n")
        for i in range(30):
            f.write(f"D_{i:02d}\t{'held' if i < 5 else 'train'}\tWG\tWG\t40\t23 Phlage, Titan of Fire's Fury|17 Forest\t{int(i == 0)}\n")
    (t / "old/decks").mkdir(parents=True)
    (t / "old/decks/E.json").write_text(json.dumps({"cards": [{"name": "Forest", "count": 40}]}))
    (t / "old/pool.tsv").write_text("deck\tsplit\tcolors\tmain_colors\tcards\nE\teval\tW\tW\t40\nT\ttrain\tW\tW\t40\n")
    seen = []
    for k in (1, 1, 2):
        d.decks(t / "p.tsv.gz", "train", 10, k, t / f"o{len(seen)}", t / "old/pool.tsv")
        L = [ln.split("\t") for ln in (t / f"o{len(seen)}/pool.tsv").read_text().splitlines()]
        assert len(L) == 12 and all(int(x[0][2:]) >= 5 and x[1] == "train" for x in L[1:11]) and L[11][:2] == ["E", "eval"]
        assert {p.stem for p in (t / f"o{len(seen)}/decks").iterdir()} == {x[0] for x in L[1:]}
        seen.append([x[0] for x in L])
    assert seen[0] == seen[1] != seen[2]                                               # the leg's number decides
    j = json.loads((t / f"o0/decks/{seen[0][1]}.json").read_text())
    assert j["cards"] == [{"name": "Phlage, Titan of Fire's Fury", "count": 23}, {"name": "Forest", "count": 17}]
    d.decks(t / "p.tsv.gz", "held", 0, 0, t / "h")
    assert [ln.split("\t")[1] for ln in (t / "h/pool.tsv").read_text().splitlines()[1:]] == ["eval"] * 4      # not the old one
    before = (t / "o0/pool.tsv").read_text()
    d.decks(t / "p.tsv.gz", "train", 10, 1, t / "o0", t / "old/pool.tsv")            # a leg that was cut off draws again, over what is there
    assert (t / "o0/pool.tsv").read_text() == before and len(list((t / "o0/decks").iterdir())) == 11

    def refused(what, src=t / "p.tsv.gz", old=t / "old/pool.tsv"):
        try:
            d.decks(src, "train", 0, 1, t / "x", old)
        except SystemExit as e:
            assert what in str(e), e
        else:
            raise AssertionError(f"went through: {what}")
    (t / "old/bad.tsv").write_text("deck\tsplit\nD_07\teval\n")                       # held out under the same name
    refused("D_07", old=t / "old/bad.tsv")
    (t / "old/decks/F.json").write_text(json.dumps({"cards": j["cards"][::-1]}))      # the same cards under another name
    (t / "old/bad.tsv").write_text("deck\tsplit\nF\teval\n")
    refused("F is held out", old=t / "old/bad.tsv")
    with gzip.open(t / "q.tsv.gz", "wt") as f:                                       # a list that doesn't say which decks were held out
        f.write("deck\tsplit\tcolors\tmain_colors\tsize\tcards\nD\ttrain\tW\tW\t40\t40 Forest\n")
    refused("old_eval", src=t / "q.tsv.gz")
    (t / "p.all.tsv.gz").write_bytes((t / "p.tsv.gz").read_bytes())                  # a list with unplayable decks
    refused("can't play", src=t / "p.all.tsv.gz")
print("draw_decks: all pass")
