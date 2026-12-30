"""Experiment 284 feasibility and paired whole-combat comparison.

Each source game contributes one reservoir-sampled legal combat root or zero.
The engine records alternatives and fresh paired finishes. Refuse to score the
screen unless the fixed design passed development, budget and timing checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import resource
import time

import numpy as np

from .common import SETS, config, deck_info, decks, interval, sha

SEED = 28401
N_FEAS = 16
N_SCREEN = 200


def stream(name, s):
    return int.from_bytes(hashlib.sha256(f'{SEED}:{name}:{s}'.encode()).digest()[:8], 'big')


def source_deals(s, stage, n):
    pool = decks(s, 'dev' if stage == 'feasibility' else 'screen')
    rng = np.random.default_rng(stream(stage, s))
    if len(pool) < 2*n:
        raise ValueError(f'{s} has {len(pool)} decks, need {2*n} independent drafts')
    ids = rng.choice(len(pool), 2*n, replace=False)
    chosen = [pool[k] for k in ids]
    drafts = [deck_info(d)['draft'] for d in chosen]
    if len(set(drafts)) != 2*n:
        raise ValueError('duplicate draft')
    deals = [(2*k, 2*k+1, int(rng.integers(1, 2**62)), 0) for k in range(n)]
    return chosen, deals, drafts


def cpu():
    r=resource.getrusage(resource.RUSAGE_SELF)
    return r.ru_utime+r.ru_stime


def read_chunk(path):
    rows=[json.loads(x) for x in path.read_text().splitlines()]
    return [r for r in rows if r.get('study_combat')], [r for r in rows if r.get('end')]


def run_set(a,s):
    from organic.env import Env, OPP_SELF
    n=N_FEAS if a.stage=='feasibility' else N_SCREEN
    chosen,deals,drafts=source_deals(s,a.stage,n)
    ex=config(s, second=True)
    out=a.out/a.stage/s
    out.mkdir(parents=True,exist_ok=True)
    os.environ['ORGANIC_SET']='fdnblbmh3'
    os.environ['ORGANIC_PLCTR']='1'
    if a.worlds:
        os.environ['C1_COMBAT_WORLDS']=str(a.worlds)
    settings=dict(set=s,stage=a.stage,engine=str(a.engine.resolve()),engine_sha=sha(a.engine),ex=ex,
                  source_deals=deals,drafts=drafts,decks=[dict(path=p,sha=sha(p)) for p in chosen],
                  streams={k:stream(k,s) for k in ('feasibility','screen','bootstrap')},worlds=a.worlds,
                  seed=SEED,selection='game-seeded reservoir',replications=4)
    setup=out/'setup.json'
    text=json.dumps(settings,sort_keys=True,indent=2)
    if setup.exists() and setup.read_text()!=text:
        raise ValueError('run manifest changed')
    setup.write_text(text)
    # One game per Go goroutine within a chunk. Each game receives all of its
    # playout rows and one share of the queue's available cores.
    parallel=min(a.parallel,n)
    for c in range(0,n,parallel):
        done=out/f'{c:04d}.done'
        if done.exists():
            continue
        if time.monotonic()>=a.deadline:
            break
        log=done.with_suffix('.jsonl')
        log.unlink(missing_ok=True)
        part=deals[c:c+parallel]
        start=time.monotonic();cc=cpu()
        env=Env(chosen,batch=len(part)*(1+ex['playout_rows']),opp=OPP_SELF,deals=part,
                mulligans=2,max_decisions=4000,extra=dict(ex,fork_log=str(log.resolve())))
        try:
            env.bind_search()
            obs=env.search_reset()
            while True:
                if obs['active'].any():
                    raise RuntimeError('study sent a game to Python')
                if not (obs['end_game']>=0).any():
                    break
                obs=env.search_step()
            stats=env.stats()
        finally:
            env.close()
        rows,ends=read_chunk(log)
        ids=[r['deal'] for r in rows]
        valid=(sorted(ids)==list(range(len(part))) and sorted(r['deal'] for r in ends)==list(range(len(part))))
        done.write_text(json.dumps(dict(valid=valid,rows=len(rows),ends=len(ends),stats=stats,
                                        wall_sec=time.monotonic()-start,cpu_sec=cpu()-cc),sort_keys=True))
        print(f'PROGRESS {s} {a.stage} games={c+len(part)}/{n} wall_sec={time.monotonic()-start:.1f} valid={valid}',flush=True)
        if not valid or any('failed' in r for r in rows):
            raise RuntimeError(f'incomplete or failed study chunk {log}')


def collect(out,stage):
    data={};timing={};fail=[]
    for s in SETS:
        rows=[];wall=cpu_sec=0.
        for file in sorted((out/stage/s).glob('*.done')):
            status=json.loads(file.read_text())
            if not status.get('valid') or status['stats'].get('Panics') or status['stats'].get('BadDeals'):
                fail.append(str(file))
            chunk,ends=read_chunk(file.with_suffix('.jsonl'))
            ends={r['deal']:r for r in ends}
            for r in chunk:
                r['source_index']=int(file.stem)+r['deal']
                if r.get('failed') or r['deal'] not in ends or ends[r['deal']].get('code',0)==3:
                    fail.append(str(file)+':'+str(r['deal']))
            rows.extend(chunk)
            wall+=status['wall_sec'];cpu_sec+=status['cpu_sec']
        data[s]=sorted(rows,key=lambda r:r['source_index'])
        timing[s]=dict(wall_sec=wall,cpu_sec=cpu_sec)
    return data,timing,fail


def mean_diff(row,finisher,control):
    vals=row.get('outcomes',{}).get(finisher)
    if vals is None:
        # No opportunity or no supported distinct plan leaves all variants unchanged.
        return 0.
    return float(100*(np.asarray(vals['tactical'])-np.asarray(vals[control])).mean())


def summarise(out,stage):
    data,timing,fail=collect(out,stage)
    n=N_FEAS if stage=='feasibility' else N_SCREEN
    counts={s:len(rows) for s,rows in data.items()}
    sums=dict(stage=stage,counts=counts,timing=timing,failed=fail,
              eligible={s:sum(r['eligible']>0 for r in rows) for s,rows in data.items()},
              supported={s:sum('outcomes' in r for r in rows) for s,rows in data.items()})
    used_wall=sum(x['wall_sec'] for x in timing.values());used_cpu=sum(x['cpu_sec'] for x in timing.values())
    sums.update(wall_sec=used_wall,cpu_sec=used_cpu,projected_wall_sec=used_wall*N_SCREEN/N_FEAS,
                projected_cpu_sec=used_cpu*N_SCREEN/N_FEAS)
    if any(counts[s]!=n for s in SETS) or fail:
        sums.update(pass_gate=False,reason='missing or failed source games')
        return sums
    measures={}
    # Shared setup time charged to ordinary generation; conservative charge the
    # measured omitted-generation work to altered slots. Per-list scoring work
    # is measured independently; a timing miss cannot be called equal cost.
    for name in ('usual','random','tactical'):
        measures[name]=sum(r.get('score_ms',{}).get(name,0.) for rows in data.values() for r in rows)
    generation=sum(r.get('generation_ms',0.) for rows in data.values() for r in rows)
    usual_generation=sum(r.get('usual_generation_ms',0.) for rows in data.values() for r in rows)
    for name in measures: measures[name]+=usual_generation
    measures['random']+=generation;measures['tactical']+=generation
    timing_ok=measures['usual']>0 and all(abs(measures[k]/measures['usual']-1)<=.05 for k in ('random','tactical'))
    sums.update(proposal_ms=measures,equal_cost=timing_ok)
    deltas={}
    for finisher in ('primary','second'):
        for control in ('usual','random','c1'):
            tag=finisher+'-'+control
            by_set={s:[mean_diff(r,finisher,control) for r in data[s]] for s in SETS}
            deltas[tag]=interval(by_set,stream('bootstrap-'+tag,'both'))
            if stage=='feasibility':
                # Gaussian sizing estimate on the paired per-source game
                # differences (screening threshold is one point).
                se=math.sqrt(sum(np.var(by_set[s],ddof=1)/N_SCREEN for s in SETS))/2
                deltas[tag]['projected_se']=se
                deltas[tag]['detectable_80_percent']=2.80*se
    sums['differences_points']=deltas
    if stage=='feasibility':
        fits=used_wall+sums['projected_wall_sec']<=4*3600 and used_cpu+sums['projected_cpu_sec']<=32*3600
        sums.update(fits_budget=fits,pass_gate=bool(fits and timing_ok),
                    reason='matched work and fixed pilot budget' if fits and timing_ok else 'timing or pilot budget unresolved')
    else:
        prior=deltas['primary-usual'];rnd=deltas['primary-random']
        gate=timing_ok and prior['mean']>=1 and prior['low']>0 and rnd['mean']>=1 and rnd['low']>0 and deltas['primary-c1']['mean']>0 and all(deltas['second-'+k]['mean']>0 for k in ('usual','random'))
        sums.update(pass_gate=bool(gate),reason='fixed paired comparison')
    return sums


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--engine',type=Path,required=True)
    parser.add_argument('--stage',choices=('feasibility','screen'),default='feasibility')
    parser.add_argument('--parallel',type=int,default=min(4,int(float(os.environ.get('CORES','4')))))
    parser.add_argument('--hours',type=float,default=.5)
    parser.add_argument('--worlds',type=int,default=0)
    a=parser.parse_args()
    if a.parallel<1 or a.worlds<0 or a.hours<=0:
        parser.error('invalid resource settings')
    a.out=a.out.resolve();a.out.mkdir(parents=True,exist_ok=True)
    a.engine=a.engine.resolve()
    os.environ['ORGANIC_LIB']=str(a.engine)
    os.environ['C1_STUDY']='combat'
    if a.stage=='screen':
        gate=a.out/'feasibility.json'
        if not gate.exists() or not json.loads(gate.read_text()).get('pass_gate'):
            raise SystemExit('fixed screen not authorized by passing feasibility')
    a.deadline=time.monotonic()+a.hours*3600
    try:
        for s in SETS:
            run_set(a,s)
    finally:
        result=summarise(a.out,a.stage)
        text=json.dumps(result,indent=2,sort_keys=True)
        (a.out/(a.stage+'.json')).write_text(text)
        print(text,flush=True)


if __name__=='__main__':
    main()
