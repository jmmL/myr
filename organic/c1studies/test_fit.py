import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from .fit import ARMS, batches, gaps, grad, initial, read_pairs, shuffle_indices, train


def fixture(split="train", n=64):
    wanted = {"train":lambda k:k>=3, "dev":lambda k:k==2,"test":lambda k:k<2}[split]
    key = next(str(k) for k in range(1000) if wanted(int(hashlib.sha256(str(k).encode()).hexdigest(),16)%10))
    rng = np.random.default_rng(3)
    return [dict(set=s,split=split,drafts=[f"{split}-{i}-L",f"{split}-{i}-R"],
                 interaction=key,features=rng.normal(size=(2,2,4)).tolist(),gaps=[.2,-.1],reversal=True,
                 plans=["a","b"],fork=["c","d"]) for s in ("fdn","mh3") for i in range(n)]


class FitTests(unittest.TestCase):
    def test_gradient(self):
        rng = np.random.default_rng(4)
        x, t = rng.normal(size=(5,2,2,4)), rng.uniform(-1,1,size=(5,2))
        w = initial(4)
        perm = np.array([4,0,1,2,3])
        g, _, _ = grad(w,x,t,perm)
        def loss():
            _, b, a = grad(w,x,t,perm)
            return a+b
        before = w[0][0,0]
        w[0][0,0] = before+1e-5
        a=loss()
        w[0][0,0] = before-1e-5
        b=loss()
        self.assertAlmostEqual(g[0][0,0], (a-b)/2e-5, places=7)

    def test_batched_and_shuffled(self):
        rows=fixture()
        p=shuffle_indices(rows)
        self.assertTrue((p!=np.arange(len(rows))).all())
        self.assertEqual(sorted(p), list(range(len(rows))))
        self.assertTrue(all(rows[i]["set"]==rows[j]["set"] for i,j in enumerate(p)))
        plan=list(batches(rows,True))
        self.assertEqual(len(plan),4)
        self.assertEqual(sorted(plan[0].tolist()+plan[1].tolist()), list(range(len(rows))))
        for ii in plan:
            self.assertEqual(sum(rows[j]["set"]=="fdn" for j in ii),32)

    def test_split_and_smoke_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"data.jsonl"
            rows=fixture(n=2)+fixture("dev",2)
            with path.open("w") as fp:
                for row in rows:
                    fp.write(json.dumps(row)+"\n")
                fp.write('{"split":"test","set":"fdn"}\n')
            self.assertEqual(len(read_pairs(path,True)["dev"]),4)
            rows[4]["drafts"]=rows[0]["drafts"]
            path.write_text("\n".join(map(json.dumps,rows)))
            with self.assertRaisesRegex(ValueError,"draft crossed"):
                read_pairs(path,True)

    def test_two_arithmetic_updates(self):
        models, mu, scale, _, logs = train(fixture(),True)
        self.assertEqual(tuple(models), ARMS)
        for arm in ARMS:
            self.assertEqual(logs[arm][-1]["updates"],2)
            self.assertEqual(logs[arm][0]["boards"],128)
            self.assertGreater(logs[arm][0]["grad_norm"],0)
        self.assertEqual(logs["unpaired"][0]["base_loss"], logs["shuffled"][0]["base_loss"])
        self.assertNotEqual(logs["shuffled"][0]["auxiliary_loss"], logs["sibling"][0]["auxiliary_loss"])


if __name__ == "__main__":
    unittest.main()
