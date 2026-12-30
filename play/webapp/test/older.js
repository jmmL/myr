// A saved game with other menus (the release before's) or from a lobby the app no longer has is never replayed: its answers
// would mean other plays, or its seed would deal other decks.
'use strict';
const { test, phone, ready } = require('./lib.js');
const { RULES, DECKS } = require('./numbers.js');
test(async ({ browser, url }) => {
  for (const [rules, decks] of [[RULES - 1, DECKS.mh3 - 1], [RULES, -1]]) {
    const c = await phone(browser, 'mh3'), p = await c.newPage();
    await c.addInitScript((g) => localStorage.getItem('webapp.game') || localStorage.getItem('done') || localStorage.setItem('webapp.game', JSON.stringify(g)), { rules, decks, set: 'mh3', seed: '5', body: '{"seed":5}', intents: '[{}]' });
    await p.goto(url);
    await ready(p);
    await p.getByText('from an older version').waitFor();
    if (await p.getByRole('button', { name: 'Resume game' }).count()) throw new Error('offered to resume it');
    await p.evaluate(() => localStorage.setItem('done', '1'));
    await p.getByRole('button', { name: 'Start again' }).tap();
    await p.getByRole('button', { name: /^start game$/i }).waitFor();
    if (await p.evaluate(() => localStorage.getItem('webapp.game'))) throw new Error('the game is still kept');
    await c.close();
  }
  console.log('a saved game with older menus, or from an older lobby: said so, and started again');
});
