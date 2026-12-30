// ENGINE=<gorge tree> node --test play/webapp/test/facts.test.js
// The phone answers card lookups itself, and must say what the Mac's server says: both are asked about the same cards
// (cards.json: Scryfall's records of ordinary, two-faced, adventure, omen, split, room, meld, planeswalker and battle cards).
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const { execFileSync } = require('node:child_process');
const { slim, facts } = require('../js/facts.js');

const cards = require('./cards.json');
const kept = new Map(cards.map((c) => [c.name, JSON.parse(JSON.stringify(slim(c)))])); // as it comes back from the phone's storage
const mine = {};
for (const c of kept.values()) for (const n of [c.name, ...(c.card_faces || []).map((f) => f.name)]) mine[n] = facts(c, n, kept.get(c.melded));

test('a part is read whole, with every part beside it', () => {
  const a = mine['Petty Theft'];
  assert.deepEqual([a.name, a.mana_cost, a.power], ['Petty Theft', '{1}{U}', undefined]);
  assert.deepEqual(a.faces.map((f) => [f.name, f.power]), [['Brazen Borrower', '3'], ['Petty Theft', undefined]]);
  assert.deepEqual(mine['Bruna, the Fading Light'].faces.map((f) => f.name), ['Bruna, the Fading Light', 'Brisela, Voice of Nightmares']);
  assert.equal(mine['Karn Liberated'].loyalty, '6');
  assert.equal(mine['Twin // Twin'].faces, undefined);
});

test('the same answers as the server', { skip: !process.env.ENGINE && 'needs ENGINE' }, () => {
  const engine = path.resolve(process.env.ENGINE), dir = fs.mkdtempSync(path.join(os.tmpdir(), 'facts-'));
  const at = (f) => path.join(dir, f);
  fs.writeFileSync(at('overlay.json'), JSON.stringify({ Replace: { [path.join(engine, 'server/gorged/webapp_facts_test.go')]: path.join(__dirname, 'facts_test.go.txt') } }));
  execFileSync('go', ['test', '-count=1', '-overlay', at('overlay.json'), '-run', 'TestFactsForTheWebVersion', './server/gorged'],
    { cwd: engine, env: { ...process.env, CARDS: path.join(__dirname, 'cards.json'), ANSWERS: at('answers.json') } });
  const server = JSON.parse(fs.readFileSync(at('answers.json'), 'utf8'));
  fs.rmSync(dir, { recursive: true });
  assert.deepEqual(JSON.parse(JSON.stringify(mine)), server);
  assert.ok(Object.keys(server).length > 20);
});
