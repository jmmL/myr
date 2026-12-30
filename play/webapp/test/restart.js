// A new game asked for inside a game from the lobby before (Restart) drops that game for good: what is answered
// before the page is left must not save it again (26 Dec 2026).
'use strict';
const fs = require('node:fs');
const { test, phone, ready } = require('./lib.js');
test(async ({ browser, url }) => {
  const c = await phone(browser, 'fdn'), p = await c.newPage();
  const saved = () => p.evaluate(() => JSON.parse(localStorage.getItem('webapp.game')));
  await p.goto(url + '?before'); await ready(p);
  await p.getByRole('button', { name: /^start game$/i }).tap();
  await p.getByRole('button', { name: /Keep/ }).tap({ timeout: 120000 });
  await p.waitForFunction(() => JSON.parse(localStorage.getItem('webapp.game') || '{}').intents, null, { timeout: 60000 });
  await p.goto(url); await ready(p);
  await p.getByRole('button', { name: 'Resume game' }).tap();
  await p.waitForSelector('[data-table-menu]', { timeout: 120000 }); await p.waitForTimeout(4000);
  const game = await saved();
  // The page is kept from leaving, so that what a slow line does in a moment can be watched.
  p.on('dialog', (d) => d.dismiss());
  await p.evaluate(() => addEventListener('beforeunload', (e) => e.preventDefault()));
  await p.evaluate((body) => { fetch('/battlesphere/api/games', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body }); }, game.body);
  await p.waitForFunction(() => !localStorage.getItem('webapp.game'), null, { timeout: 30000, polling: 20 });
  await p.addScriptTag({ content: fs.readFileSync(`${__dirname}/player.js`, 'utf8') });
  await p.evaluate(() => __play()); // play on in the page being left
  await p.waitForTimeout(15000);
  if (!await p.evaluate(() => __st.clicks && !!document.querySelector('[data-table-menu]'))) throw new Error('the old game was not played on');
  if (await saved()) throw new Error('the game that was left saved itself again');
  console.log('a new game from inside an older one: the old one stays dropped');
});
