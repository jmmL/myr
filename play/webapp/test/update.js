// node update.js SET : a game begun on the release that is out (OLD), the new build put in its place, then the game resumed
// and finished on the new one, offline. When the new one has other menus (RULES), it says that the game can't be resumed, and a new one starts.
const { test, phone, ready, log, shot, finish, clean } = require('./lib.js');
const { RULES, DECKS } = require('./numbers.js');
test(async ({ browser, url, use, args: [set] }) => {
  use(process.env.OLD);
  const c = await phone(browser, set), game = async (p) => JSON.parse(await p.evaluate(() => localStorage.getItem('webapp.game')));
  let p = await c.newPage(); await p.goto(url); await ready(p);
  await p.getByRole('button', { name: /^start game$/i }).tap();
  await p.getByRole('button', { name: /Keep/ }).tap({ timeout: 90000 });
  // lands and spells at random, and pass
  for (let i = 0; i < 40; i++) {
    await p.waitForTimeout(500);
    await p.evaluate(() => { const f = [...document.querySelectorAll('.face[data-tone=offered]')].filter((e) => !e.disabled && e.getClientRects().length); if (f.length && Math.random() < 0.8) f[Math.floor(Math.random() * f.length)].click(); });
    await p.waitForTimeout(200); await p.keyboard.press('Space');
  }
  await p.waitForTimeout(5000);
  const g = await game(p), first = JSON.parse(g.intents);
  await p.close();
  use([process.env.BUILD, process.env.OLD]); // as published: the last release's files stay beside the new ones, for a page that is still the old one
  if (g.rules !== RULES) {
    p = await c.newPage(); await p.goto(url); await p.waitForTimeout(6000); await ready(p);
    await p.getByText('from an older version').waitFor();
    if (await p.getByRole('button', { name: 'Resume game' }).count()) throw new Error('offered to resume a game with other menus');
    await shot(p, `update-${set}`);
    await p.getByRole('button', { name: 'Start again' }).tap();
    await p.getByRole('button', { name: /^start game$/i }).tap();
    await p.getByRole('button', { name: /Keep/ }).waitFor({ timeout: 90000 });
    const n = await game(p);
    if (n?.rules !== RULES || n?.decks !== DECKS[set]) throw new Error(`the new game has rules ${n?.rules}, lobby ${n?.decks}`);
    await c.setOffline(true);
    const s = await finish(p, 300000);
    clean(await log(p));
    return console.log(`update ${set}: a game of the old version (${first.length} decisions) isn't resumed and says so; a new one finished offline (${s.over})`);
  }
  for (const time of ['once', 'twice']) {
    p = await c.newPage(); await p.goto(url); await p.waitForTimeout(6000); await ready(p);
    await p.getByRole('button', { name: 'Resume game' }).tap();
    await p.waitForSelector('[data-table-menu]', { timeout: 120000 }); await p.waitForTimeout(4000);
    const now = JSON.parse((await game(p)).intents);
    if (JSON.stringify(now.slice(0, first.length)) !== JSON.stringify(first)) throw new Error(`resumed ${time}: ${now.length} decisions, not the ${first.length} of the old game`);
    if (time === 'once') { await shot(p, `update-${set}`); await p.close(); }
  }
  await c.setOffline(true);
  const s = await finish(p, 300000);
  // A new game after it is dealt from the lobby as it is now, whatever the old one began with.
  const lobby = DECKS[set];
  const old = g.decks || 1;
  if (old !== lobby) {
    const lobbyAgain = p.waitForNavigation({ timeout: 60000 });
    await p.evaluate((body) => { fetch('/battlesphere/api/games', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body }); }, g.body);
    await lobbyAgain; await ready(p);
    await p.getByRole('button', { name: /^start game$/i }).tap();
    await p.getByRole('button', { name: /Keep/ }).waitFor({ timeout: 90000 });
    const n = await game(p);
    if (n?.decks !== lobby) throw new Error(`the new game is from lobby ${n?.decks}, not ${lobby}`);
  }
  clean(await log(p));
  console.log(`update ${set}: ${first.length} decisions of the old version resumed twice and finished (${s.over}); lobby ${old}, new games ${lobby}`);
});
