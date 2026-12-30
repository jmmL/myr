import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from .rival import compare, passes, trigger_rows, validate_plant


def make_orgw(path, modified=()):
    weights = np.zeros((32, 2), dtype='<f4')
    for j in modified:
        weights[j, 0] = 1.
    header = json.dumps(dict(cfg={}, tensors={'act.weight': [0, [32, 2]], 'other': [64, [1]]})).encode()
    path.write_bytes(b'ORGW1\n' + struct.pack('<I', len(header)) + header + weights.tobytes() + struct.pack('<f', 1.))


class RivalTests(unittest.TestCase):
    def test_planted_network_validation(self):
        with tempfile.TemporaryDirectory() as d:
            parent, weak = Path(d) / 'a.orgw', Path(d) / 'b.orgw'
            make_orgw(parent)
            make_orgw(weak, (5,))
            validate_plant(parent, weak)
            make_orgw(weak, (5, 6))
            with self.assertRaisesRegex(ValueError, 'only the block embedding'):
                validate_plant(parent, weak)

    def test_trigger_checks(self):
        x = dict(rival=True, deal=0, step=12, default='a', chosen='b')
        self.assertEqual(trigger_rows([dict(events=[x])], 'change'), ([[(0, 12, 'a')]], 1))
        with self.assertRaisesRegex(ValueError, 'more than one'):
            trigger_rows([dict(events=[x, x])], 'change')
        with self.assertRaisesRegex(ValueError, 'arm specification'):
            trigger_rows([dict(events=[x])], 'usual')

    def test_reuse_unchanged_and_match_triggers(self):
        def fake(out, side, split, n, seed, mode, second, rule, arm, target, raw):
            return [dict(index=i, group=[f'{side}-{i}-a', f'{side}-{i}-b'],
                         score={'usual': .5, 'random': .5, 'change': .75}[arm],
                         events=[dict(rival=True, deal=0, step=12 if rule == 'attack' else 20,
                                      default='a', chosen='a' if arm == 'usual' else 'b')]) for i in range(n)]
        with tempfile.TemporaryDirectory() as tmp, patch('organic.c1studies.rival.paired', side_effect=fake) as call:
            out = Path(tmp)
            _, first, base = compare(out / 'a', 'attack', 2, 1, 'train')
            _, second, again = compare(out / 'b', 'block', 2, 1, 'train', reuse=base)
            self.assertEqual(call.call_count, 10)
            self.assertEqual(first, second)
            self.assertEqual(again, base)
            self.assertTrue(passes(first, second))
            self.assertEqual(first['usual']['mean'], .25)


if __name__ == '__main__':
    unittest.main()
