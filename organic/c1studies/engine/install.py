"""Install experiment-only hooks into a disposable engine source tree."""
import argparse
from pathlib import Path
import shutil


def install(source: Path) -> None:
    package = source / 'organic'
    target = package / 'fork268.go'
    content = target.read_text()
    edits = {
        'type forkSlot struct {': 'type forkSlot struct {\n\tstudy *studyState',
        'func (e *Env) forkNewGame(sl *slot) {': '''func (e *Env) forkNewGame(sl *slot) {
    if studyMode() != "" {
        e.studyNewGame(sl)
        return
    }''',
        'func (e *Env) forkGameEnd(sl *slot, i int) {': '''func (e *Env) forkGameEnd(sl *slot, i int) {
    if studyMode() != "" {
        e.studyGameEnd(sl, i)
    }''',
        'func (e *Env) forkPick(sl *slot, i int) dirac.Action {': '''func (e *Env) forkPick(sl *slot, i int) dirac.Action {
    if studyMode() != "" {
        return e.studyPick(sl, i)
    }''',
    }
    for old, new in edits.items():
        if content.count(old) != 1:
            raise ValueError(f'Cannot anchor study hook: {old}')
        content = content.replace(old, new, 1)
    target.write_text(content)
    # Port exp 324's full-chain search entry points onto the corrected engine.
    target = package / 'playout.go'
    content = target.read_text()
    edits = {
        'type playout struct {': 'type playout struct {\n studyChains [][]dirac.Action',
        'gumbel := cfg.PlayoutGumbel && po.ev.model == 0': '''if len(po.studyChains) > 0 { capN = n }
    gumbel := cfg.PlayoutGumbel && po.ev.model == 0''',
        'a := sl.d.Options[sl.optMap[j]]\n\t\tpo.acts = append(po.acts, a)': '''var a dirac.Action
        if len(po.studyChains)>0 { a=po.studyChains[j][0] } else { a=sl.d.Options[sl.optMap[j]] }
        po.acts = append(po.acts, a)''',
        'if !ok { // the move is not legal in this world (should not happen: the seat sees everything the move names)': '''if ok {
        s.Apply(a1)
        if len(po.studyChains)>0 { ok=studyPlaySearchChain(&sl.s,r,po.studyChains[c][1:]) }
    }
    if !ok { // the move is not legal in this world (should not happen: the seat sees everything the move names)''',
        's.Apply(a1)\n\tr.rng = splitmix(po.ds': 'r.rng = splitmix(po.ds',
    }
    for old, new in edits.items():
        if content.count(old) != 1:
            raise ValueError(f'Cannot anchor 324 chain hook: {old}')
        content = content.replace(old, new, 1)
    target.write_text(content)
    for path in Path(__file__).parent.glob('*.go'):
        shutil.copy2(path, package / path.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    install(parser.parse_args().source)
