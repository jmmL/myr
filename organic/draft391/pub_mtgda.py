"""mtgda v3 (public, huggingface pier97/mtgda rev 2039c732; code github pier-tmp/mtgda de977a8a), a transformer that ranks a pack the way 17Lands players picked.
pub_mtgda.py SET : encodes the set's cards once -> /tmp/bots/mtgda_SET.npy. Pick: see bots.py"""
import importlib.util, json, sys, types, numpy as np, onnxruntime as ort
M, S = '/tmp/bots/mtgda/', '/home/user/pier-tmp/mtgda/src/mtgda/'
pk = types.ModuleType('mtgda'); pk.__path__ = [S]; sys.modules['mtgda'] = pk  # its own __init__ wants transformers; only the card reader is needed
from mtgda.features import CardFeaturizer
from mtgda.config import PATTERNS_DIR
from mtgda.cards import CardDatabase
from tokenizers import Tokenizer
if __name__ == '__main__':
    from simlib import Table
    t = Table(f'/tmp/w/{sys.argv[1]}_facts.json'); db = CardDatabase.from_json(M + 'cards.json'); f = CardFeaturizer(PATTERNS_DIR); C = []
    for n in t.names:
        try: C.append(db.resolve(n))
        except KeyError: C.append(db.resolve(n.split(' // ')[0]))
    k = Tokenizer.from_file(M + 'tokenizer.json'); k.enable_truncation(224); k.enable_padding(pad_id=1, pad_token='<pad>'); e = k.encode_batch([f.text(c) for c in C]); print(e[0].tokens[:12], f.text(C[0])[:200])
    o = ort.InferenceSession(M + 'card_encoder.onnx', providers=['CPUExecutionProvider']); V = np.concatenate([o.run(['card_features'], dict(input_ids=np.array([x.ids for x in e[i:i + 32]], np.int64), attention_mask=np.array([x.attention_mask for x in e[i:i + 32]], np.int64), numeric_features=np.stack([f.numeric(c) for c in C[i:i + 32]]).astype(np.float32), regex_flags=np.stack([f.regex(c) for c in C[i:i + 32]]).astype(np.float32)))[0] for i in range(0, len(C), 32)])
    np.save(f'/tmp/bots/mtgda_{sys.argv[1]}.npy', V); print(V.shape)
