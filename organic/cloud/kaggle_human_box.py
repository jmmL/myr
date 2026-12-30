"""Upload a minimal private human-training overlay from committed source.

Attach to the existing mtg-rl-box-17x base solely for the generic Kaggle command
runner. The human trainer uses pinned portable card tables, not its old engine.
"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'organic/runs/283-human-play'
FILES = ['organic/human_data.py','organic/human_pretrain.py','organic/human_full.py','organic/sealed/mh3.tsv','organic/sealed/mh3-30dec.tsv','organic/sealed/fdn-30dec.tsv','organic/model.py','organic/env.py','organic/card_rows.py','organic/card_rows/fdnblbmh3.npz',
         'organic/cores.py','organic/heavy_guard.py','organic/learner_opts.py','organic/export_go.py','organic/cloud/kaggle_human_fit.sh']
KAGGLE = os.environ.get('KAGGLE',str(Path.home()/'.local/bin/kaggle'))


def user():
    if os.environ.get('KAGGLE_USERNAME'):
        return os.environ['KAGGLE_USERNAME']
    config = Path.home()/'.kaggle/kaggle.json'
    if config.exists():
        return json.loads(config.read_text())['username']
    python = Path.home()/'.local/share/uv/tools/kaggle/bin/python'
    return subprocess.check_output([str(python),'-c','from kaggle.api.kaggle_api_extended import KaggleApi; a=KaggleApi(); a.authenticate(); print(a.get_config_value("username"))'],text=True).strip().splitlines()[-1].strip()  # the tool prints its "outdated version" warning first


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--slug',default='mtg-rl-human-283')
    args=parser.parse_args()
    revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    with tempfile.TemporaryDirectory(prefix='human283-box-') as temp:
        path=Path(temp)
        with tarfile.open(path/'human283.tgz','w:gz') as tar:
            for name in FILES:
                data=subprocess.check_output(['git','show',f'{revision}:{name}'],cwd=ROOT)
                entry=tarfile.TarInfo(name);entry.size=len(data);tar.addfile(entry,io.BytesIO(data))
            tar.add(RUN/'pilot2-shards/cards_meta.pt',arcname='organic/human_cards_meta.pt')
            resume=RUN/'pretrained/resume.pt'
            if resume.exists():
                tar.add(resume,arcname='organic/runs/283-human-play/pretrained/resume.pt')
            data=f'top={revision}\ncard_table=liborganic-283, pinned 245 unified\n'.encode()
            entry=tarfile.TarInfo('HUMAN_BUILD_INFO');entry.size=len(data);tar.addfile(entry,io.BytesIO(data))
        metadata={'id':f'{user()}/{args.slug}','title':f'Private human replay trainer {args.slug}','licenses':[{'name':'other'}]}
        (path/'dataset-metadata.json').write_text(json.dumps(metadata))
        print(f'Committed source {revision}; private overlay {((path/"human283.tgz").stat().st_size)/2**20:.2f} MiB',flush=True)
        ident=metadata['id']
        existing=subprocess.run([KAGGLE,'datasets','status',ident],capture_output=True).returncode==0
        cmd=[KAGGLE,'datasets','version' if existing else 'create','-p',str(path)]
        if existing:cmd+=['-m',f'exp 283 {revision[:10]}']
        subprocess.run(cmd,check=True)
        for _ in range(60):
            check=subprocess.run([KAGGLE,'datasets','status',ident],capture_output=True,text=True)
            if check.returncode==0 and 'ready' in (check.stdout+check.stderr).lower():
                print('Private overlay ready',flush=True);return
            time.sleep(15)
        raise TimeoutError('Private Kaggle overlay did not become ready')


if __name__=='__main__':main()
