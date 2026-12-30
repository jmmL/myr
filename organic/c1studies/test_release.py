import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from .release import check, digest, verify, LIB
from .common import partition
from .teacher import agreement, label


class Checks(unittest.TestCase):
    def test_release(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/LIB).write_text("test")
            (root/"tables").mkdir()
            (root/"tables/cards").write_text("cards")
            (root/"lists").mkdir()
            for s,n in (("fdn",286),("mh3",326)):
                path=root/"lists"/(s+".tsv.gz")
                path.write_text(s)
                report=root/"lists"/(s+".report.json")
                row=dict(booster_cards=n,playable=n,not_playable=[],playable_but_in_no_training_deck=[],
                         random_match_ups_refused=0,sha256=digest(path))
                report.write_text(json.dumps(row))
            report.write_text(json.dumps(dict(row,playable=291)))
            with self.assertRaises(ValueError):verify(root)
            report.write_text(json.dumps(row))
            (root/"verified.json").write_text(json.dumps(dict(engine="abc",files=verify(root))))
            check(root)
            (root/LIB).write_text("changed")
            with self.assertRaises(ValueError):check(root)

    def test_split(self):
        row=dict(split="held",old_eval="1",draft="a")
        self.assertEqual(partition(row),"old")
        with self.assertRaises(ValueError):partition(dict(row,split="train"))

    def test_confirmation(self):
        self.assertEqual(agreement(dict(q=[0,1],scores=[-1]*32)),1.)
        self.assertIsNone(label(dict(seed=12,scores=[[1]*32],confirm=[[-1]*32]),"mh3","dev",{}))
