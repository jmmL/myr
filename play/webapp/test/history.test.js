// node --test history.test.js : what the history reads from a game's record, and how a lesson's answers come together.
'use strict';
const test = require('node:test'), assert = require('node:assert');
const { facts, merge, gist } = require('../js/history.js');
const lines = (...rows) => rows.map((r) => JSON.stringify(r)).join('\n') + '\n';
const record = (winner, events, intents = [], human = 0) => ({
  json: JSON.stringify({ state: 'finished', winner, turns: 7, bot_policy: 'a10-po', seats: [0, 1].map((i) => ({ deck: 'D' + i, deck_id: 'D' + i, ...(i === human && { human: true }) })) }),
  events: lines(...events), intents: lines(...intents),
});
const ask = [{ seq: 0, kind: 20, player: 1, text: 'mulligan' }, { seq: 1, kind: 20, text: 'mulligan' }, { seq: 2, kind: 20, text: 'mulligan' }];

test('a lost game on the draw, after a mulligan', () => {
  const f = facts(record(1, [...ask, { seq: 3, kind: 20, text: 'mulligan' }, { seq: 4, kind: 9, player: 1, amount: 1 }, { seq: 9, kind: 18, text: 'life total is 0 or less' }],
    [{ seq: 0, player: 1, choices: [0] }, { seq: 1, player: 0, choices: [1] }, { seq: 2, player: 0, choices: [0] }, { seq: 3, player: 0, choices: [4] }, { seq: 5, player: 0, choices: [1] }]));
  assert.deepEqual(f, { result: 'lost', conceded: false, onPlay: false, turns: 7, mulligans: 1, botMulligans: 0, deck: 'D0', botDeck: 'D1', bot: 'a10-po' });
});
test('who gave up, who won, and the other seat', () => {
  const start = { seq: 3, kind: 9, amount: 1 }, gave = { seq: 9, kind: 18, text: 'conceded' };
  assert.deepEqual([facts(record(1, [start, gave])).conceded, facts(record(1, [start, gave])).onPlay], [true, true]);
  const f = facts(record(1, [start, gave], [], 1));
  assert.deepEqual([f.result, f.conceded, f.onPlay, f.deck, f.botDeck], ['won', false, false, 'D1', 'D0']);
  assert.equal(facts(record(null, [start])).result, 'draw');
});
test('a lesson comes in parts', () => {
  const step = (n) => ({ seat: 0, say: n ? ['play ' + n] : [], view: { n } });
  const part = (best, more) => ({ state: 'found', more, lesson: { turn: 5, own_win: 0.2, best_win: 0.6, own: [step(0), step(1)], best } });
  assert.equal(merge(undefined, { state: 'looking' }, 0), undefined);
  assert.deepEqual(merge(undefined, { state: 'none', more: true }, 0), { state: 'none', more: true });
  let l = merge(undefined, part([step(0), step(2)], true), 0);
  assert.equal(merge(l, { state: 'none' }, 0), l);
  assert.equal(merge(l, part([step(9)], true), 5), l); // steps between are missing
  l = merge(l, { ...part([step(3)], false), lesson: { ...part([step(3)]).lesson, own: [] } }, 2);
  assert.deepEqual(l.lines.best.map((s) => s.view.n), [0, 2, 3]);
  assert.deepEqual(gist(l), { state: 'found', more: false, onTurn: 5, ownWin: 0.2, bestWin: 0.6, own: [{ seat: 0, say: ['play 1'] }], best: [{ seat: 0, say: ['play 2'] }, { seat: 0, say: ['play 3'] }] });
});

test('the Mac\'s server reads the same from the same record', { skip: !process.env.ENGINE && 'needs ENGINE' }, () => {
  const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
  const { execFileSync } = require('node:child_process');
  const start = { seq: 4, kind: 9, amount: 1 }, gave = { seq: 9, kind: 18, text: 'conceded' }, twice = [{ seq: 1, choices: [1] }, { seq: 2, choices: [1] }, { seq: 3, choices: [0] }, { seq: 5, choices: [2] }];
  const four = [...ask, { seq: 3, kind: 20, text: 'mulligan' }, { seq: 5, kind: 20, text: 'mulligan' }];
  const records = [
    record(0, [...ask, start], [{ seq: 0, player: 1, choices: [1] }, { seq: 1, choices: [0] }, { seq: 2, choices: [3] }]),
    record(1, [...four, start, gave], twice), record(1, [...four, start, gave], twice, 1), record(null, [start]), record(undefined, []),
    record(1, [...four, gave], twice.slice(0, 2)), // given up before a hand was kept
    record(0, [...ask, start, { ...gave, player: 1 }], [{ seq: 0, player: 1, choices: [1] }, { seq: 0, player: 1, choices: null }]),
    // RECORDS: a folder of real ones (<table>/1.json and so on), such as the Mac's play/data-aline
    ...(process.env.RECORDS ? fs.readdirSync(process.env.RECORDS).map((d) => path.join(process.env.RECORDS, d, '1.')).filter((f) => fs.existsSync(f + 'json')).map((f) => ({ json: fs.readFileSync(f + 'json', 'utf8'), intents: fs.readFileSync(f + 'intents', 'utf8'), events: fs.readFileSync(f + 'events', 'utf8') })).filter((r) => { const m = JSON.parse(r.json); return m.state === 'finished' && m.seats.length === 2; }) : []),
  ];
  const engine = path.resolve(process.env.ENGINE), dir = fs.mkdtempSync(path.join(os.tmpdir(), 'history-'));
  records.forEach((r, i) => {
    fs.mkdirSync(path.join(dir, 'games', 'g' + i), { recursive: true });
    for (const ext of ['json', 'intents', 'events']) fs.writeFileSync(path.join(dir, 'games', 'g' + i, '1.' + ext), r[ext]);
    fs.writeFileSync(path.join(dir, 'games', 'g' + i, 'played.json'), JSON.stringify({ id: String(i) }));
  });
  const overlay = path.join(dir, 'overlay.json'), answers = path.join(dir, 'answers.json');
  fs.writeFileSync(overlay, JSON.stringify({ Replace: { [path.join(engine, 'server/history/webapp_history_test.go')]: path.join(__dirname, 'history_test.go.txt') } }));
  execFileSync('go', ['test', '-count=1', '-overlay', overlay, '-run', 'TestFactsForTheWebVersion', './server/history'], { cwd: engine, env: { ...process.env, GAMES: path.join(dir, 'games'), ANSWERS: answers } });
  const server = JSON.parse(fs.readFileSync(answers, 'utf8'));
  fs.rmSync(dir, { recursive: true });
  assert.equal(server.length, records.length);
  for (const { id, ended, ...theirs } of server) assert.deepEqual(theirs, JSON.parse(JSON.stringify(facts(records[+id]))), 'record ' + id + ', ended ' + ended);
  console.log(records.length + ' records read alike');
});
