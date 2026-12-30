// node history.js : a game with a mulligan, given up at once, is in the history after the page is opened again, and in the exported file.
'use strict';
const fs = require('node:fs');
const { test, phone, ready, log, clean, shot } = require('./lib.js');
test(async ({ browser, url }) => {
  const c = await phone(browser, 'fdn', { acceptDownloads: true });
  let p = await c.newPage();
  await p.goto(url); await ready(p);
  await p.getByRole('button', { name: /^start game$/i }).tap();
  await p.getByRole('button', { name: /Mulligan/ }).tap({ timeout: 120000 });
  await p.getByRole('button', { name: /Keep/ }).waitFor({ timeout: 60000 });
  await p.getByRole('button', { name: /Keep/ }).tap();
  const bottom = p.getByRole('button', { name: /^Bottom 1 Card/ });
  await bottom.waitFor({ timeout: 30000 });
  await p.locator('button').filter({ hasText: /Land|Creature|Instant|Sorcery|Artifact|Enchantment/ }).nth(3).tap(); // not the first: its number must not count as a mulligan
  await bottom.tap();
  // Taken back and answered again: the record keeps the answer taken back.
  await p.locator('[data-cluster-undo]:enabled').first().tap({ timeout: 60000 });
  await bottom.waitFor({ timeout: 30000 });
  await p.locator('button').filter({ hasText: /Land|Creature|Instant|Sorcery|Artifact|Enchantment/ }).nth(3).tap();
  await bottom.tap();
  // The menu offers it once the person has a choice in a turn, and closes when the game moves on.
  const give = p.locator('[data-menu-concede]');
  for (let i = 0; !await give.isVisible(); i++) {
    if (i === 20) throw new Error('no Concede in the menu');
    await p.locator('[data-table-menu]').first().tap();
    await p.waitForTimeout(3000);
  }
  // The phone has closed the history's database meanwhile: the first use of it fails.
  await p.evaluate(() => {
    const real = IDBDatabase.prototype.transaction;
    window.__refused = 0;
    IDBDatabase.prototype.transaction = function (...a) {
      if (this.name === 'battlesphere.history' && !window.__refused++) throw new DOMException('connection lost', 'UnknownError');
      return real.apply(this, a);
    };
  });
  await give.tap();
  await give.filter({ hasText: 'Tap again' }).tap();
  await p.getByText('You Lost').first().waitFor({ timeout: 30000 });
  await p.waitForFunction(() => !localStorage.getItem('webapp.game'), null, { timeout: 15000 });
  if (!await p.evaluate(() => window.__refused)) throw new Error('the history was not used');
  clean(await log(p));
  await p.close();
  p = await c.newPage(); await p.goto(url); await ready(p);
  await p.getByRole('link', { name: 'History' }).tap();
  const row = await p.locator('.history li').innerText({ timeout: 10000 });
  if (!/Conceded/.test(row) || !/1 mulligan/.test(row) || !/0 won, 1 lost \(1 conceded\)/.test(await p.locator('.history .counts').innerText())) throw new Error('the History page says: ' + row);
  await shot(p, 'history-page');
  await p.getByRole('link', { name: 'New Game' }).tap();
  await p.locator('#wa-gear').tap();
  const send = p.getByRole('button', { name: 'Export games (1)' });
  await send.waitFor({ timeout: 5000 });
  await shot(p, 'history-settings');
  const [d] = await Promise.all([p.waitForEvent('download'), send.tap()]);
  const all = JSON.parse(fs.readFileSync(await d.path(), 'utf8')), g = all.games[0];
  if (all.battlesphere !== 'history' || all.games.length !== 1 || g.result !== 'lost' || !g.conceded || g.mulligans !== 1 || !g.deck || !g.botDeck || !g.record.intents || g.lessons.length) {
    throw new Error('exported: ' + JSON.stringify({ ...g, record: undefined }));
  }
  const undone = (g.record.undone || '').split('\n').filter(Boolean).map((l) => JSON.parse(l));
  if (undone.length !== 1 || !undone[0].intents.length || !undone[0].head) throw new Error('undone moves in the record: ' + g.record.undone);
  clean(await log(p));
  console.log('history: a game given up after a mulligan is kept, and exported as ' + d.suggestedFilename());
});
