// node game.js SET WxH : first visit online, then offline: reopen with its styles, play a whole game, start another.
const { test, phone, desktop, ready, log, shot, finish, clean, assertNoRafStorm } = require('./lib.js');
test(async ({ browser, url, args: [set, size] }) => {
  const [width, height] = size.split('x').map(Number), name = `${set}-${size}`;
  const isDesktop = width >= 1024;
  const c = isDesktop
    ? await desktop(browser, set, { viewport: { width, height } })
    : await phone(browser, set, { viewport: { width, height }, deviceScaleFactor: 2 });
  const press = (loc) => (isDesktop ? loc.click() : loc.tap());
  let p = await c.newPage();
  await p.goto(url); await ready(p); await p.waitForTimeout(1500); await p.close();
  await c.setOffline(true);
  p = await c.newPage(); await p.goto(url); await ready(p);
  const bare = await p.evaluate(() => [...document.querySelectorAll('link[rel=stylesheet][href*="battlesphere"]')].filter((l) => { try { return !l.sheet || !l.sheet.cssRules.length; } catch (_) { return true; } }).map((l) => l.getAttribute('href')));
  if (bare.length) throw new Error('styles missing offline: ' + bare);
  await shot(p, name + '-lobby');
  await press(p.getByRole('button', { name: 'Start Game' }));
  if (isDesktop) {
    await p.waitForSelector('[data-table-menu]', { timeout: 120000 });
    if (!await p.evaluate(() => document.querySelector('[data-rail-side="hidden"]') !== null)) {
      throw new Error('desktop game did not open with the shipped default hidden rail');
    }
  }
  // Opening hands are smoothed unless turned off, and the saved game says so: it is dealt again from this request.
  const smoother = async () => /"hand_smoother":\s*(\d)/.exec(JSON.parse(await p.evaluate(() => localStorage.getItem('webapp.game')) || '{}').body)?.[1];
  await p.getByRole('button', { name: /Keep/ }).waitFor({ timeout: 90000 });
  if (await smoother() !== '3') throw new Error('hand smoother of a new game: ' + await smoother());
  setTimeout(() => shot(p, name + '-mid').catch(() => {}), 45000);
  const s = await finish(p);
  const raf = await assertNoRafStorm(p);
  await shot(p, name + '-end');
  if (await p.evaluate(() => localStorage.getItem('webapp.game'))) throw new Error('a finished game is still saved');
  // The game is in the history on the device, as the screen said it ended.
  const [g, all] = await p.evaluate(async () => [(await gameHistory.games()), JSON.parse(await new Blob(await gameHistory.file()).text())]);
  const says = { won: 'You Won', lost: 'You Lost', draw: 'Draw' };
  if (g.length !== 1 || says[g[0].result] !== s.over || g[0].conceded || g[0].by !== 'test' || g[0].turns < 1 || g[0].set !== set || !g[0].net || !g[0].engine) throw new Error('in the history: ' + JSON.stringify(g));
  if (JSON.parse(all.games[0].record.json).state !== 'finished' || all.games[0].record.intents.length < 1000) throw new Error('the record is not whole');
  clean(await log(p));
  await press(p.getByRole('button', { name: /New Game/ }).first());
  await p.getByRole('button', { name: /Keep/ }).waitFor({ timeout: 60000 });
  if (await smoother() !== '3') throw new Error('hand smoother of New Game: ' + await smoother());
  console.log(`${name}: a whole game offline (${s.over}, ${s.clicks} presses, raf peak ${raf.peak}/s), and a new one`);
});
