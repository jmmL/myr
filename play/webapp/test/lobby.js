// node lobby.js SET : the engine takes every deck of the lobby, two at a time. The server judges the decks before it counts
// its tables, so "limit reached" means that it took them.
'use strict';
const { test, phone, ready, shot } = require('./lib.js');
test(async ({ browser, url, args: [set] }) => {
  const p = await (await phone(browser, set)).newPage();
  await p.goto(url);
  await ready(p);
  const r = await p.evaluate(async () => {
    const all = (await (await fetch('/battlesphere/api/decks')).json()), decks = all.decks || all;
    const bad = decks.filter((d) => d.refused).map((d) => d.name + ': ' + d.refused);
    let taken = 0;
    for (let i = 0; i < decks.length; i += 2) {
      const pair = [decks[i], decks[i + 1] || decks[0]];
      const a = await fetch('/battlesphere/api/games', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ format: 'constructed', human_deck: pair[0].id, bot_deck: pair[1].id, mulligans: 2 }) });
      const text = await a.text();
      if (a.ok || /on-demand table limit/.test(text)) taken += 2;
      else bad.push(pair.map((d) => d.name) + ': ' + text);
    }
    return { n: decks.length, taken, bad };
  });
  if (r.bad.length || r.taken < r.n) throw new Error(JSON.stringify(r).slice(0, 2000));
  // Smooth Opening Hands, turned off: the game says so, and the lobby remembers it. (The tables above are used up: a new page.)
  // Where the bot has answered first, there is a game in progress to discard.
  const again = async () => {
    await p.goto(url); await ready(p);
    await p.getByText(/More options|Discard it/).first().waitFor();
    const old = p.getByRole('button', { name: /Discard it/ });
    if (await old.count()) await old.tap();
  };
  await again();
  const box = async () => { await p.getByText('More options').tap(); return p.getByLabel('Smooth Opening Hands'); };
  let b = await box();
  if (!await b.isChecked()) throw new Error('hands are not smoothed by default');
  await b.tap();
  await p.getByRole('button', { name: /^start game$/i }).tap();
  await p.getByRole('button', { name: /Keep/ }).waitFor({ timeout: 90000 });
  const g = JSON.parse(await p.evaluate(() => localStorage.getItem('webapp.game')));
  if (!/"hand_smoother":\s*0/.test(g.body)) throw new Error('turned off, but the game was made with ' + g.body);
  await again();
  b = await box();
  if (await b.isChecked()) throw new Error('the lobby forgot that it was turned off');
  await shot(p, `${set}-smoother-off`);
  console.log(`${set} lobby: all ${r.n} decks accepted`);
});
