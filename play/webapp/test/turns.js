// node turns.js SET WxH : lose a game offline, go back through it by turns, see each turn's win chance, and look for a better line in one turn.
const { test, phone, desktop, ready, log, shot, finish, clean } = require('./lib.js');
test(async ({ browser, url, args: [set, size] }) => {
  const [width, height] = size.split('x').map(Number), name = `turns-${set}-${size}`, big = width >= 1024;
  const c = big ? await desktop(browser, set, { viewport: { width, height } }) : await phone(browser, set, { viewport: { width, height }, deviceScaleFactor: 2 });
  const press = (loc) => (big ? loc.click() : loc.tap());
  const p = await c.newPage();
  await p.goto(url); await ready(p); await p.waitForTimeout(1500);
  await c.setOffline(true);
  await press(p.getByRole('button', { name: 'Start Game' }));
  for (let i = 0; await finish(p), !await p.getByText('You Lost').count(); i++) { // the presses are at random, so most games are lost
    if (i === 4) throw new Error('five games and none lost');
    await press(p.getByRole('button', { name: /New Game/ }).first());
    await p.getByRole('button', { name: /Keep/ }).waitFor({ timeout: 60000 });
  }
  const main = p.locator('[data-lesson]').first(); // a search under way there ends when a turn is tried
  await main.filter({ hasText: 'Find Turning Point' }).waitFor({ timeout: 60000 });
  await press(main);
  await main.filter({ hasText: 'Stop' }).waitFor({ timeout: 5000 });
  await press(main);
  await press(p.locator('[data-turn-back]').first());
  const back = p.locator('.turnback'), turn = async () => +await back.getAttribute('data-turn');
  const before = p.getByRole('button', { name: 'Turn Before' }), after = p.getByRole('button', { name: 'Turn After' }), chance = p.locator('.turnback .turn small');
  const last = await turn(), seen = [last];
  if (await after.isEnabled()) throw new Error('it does not open at the last turn');
  await chance.filter({ hasText: /% to Win|No Choices/ }).waitFor({ timeout: 60000 });
  await shot(p, name + '-1-last');
  const chances = [parseInt(await chance.innerText())];
  while (await before.isEnabled()) {
    await press(before);
    if (await turn() >= seen.at(-1)) throw new Error(`turn ${await turn()} after ${seen.at(-1)}`);
    seen.push(await turn());
    await chance.filter({ hasText: /% to Win|No Choices/ }).waitFor({ timeout: 60000 });
    await p.waitForTimeout(300);
    chances.push(parseInt(await chance.innerText()));
  }
  await shot(p, name + '-2-first');
  let worst = 0;
  for (; ; await press(after)) {
    await p.waitForTimeout(300);
    if (/Biggest Drop/.test(await chance.innerText())) { worst = await turn(); await shot(p, name + '-3-worst'); break; }
    if (!await after.isEnabled()) break;
  }
  if (!worst && Math.max(...chances.filter((c) => c >= 0)) >= 25) throw new Error(`chances ${chances} and no biggest drop`);
  await press(p.locator('.turnback .done')); // the search that runs behind the turns
  await press(main);
  await press(p.locator('[data-turn-back]').first());
  if (await turn() !== (worst || last)) throw new Error('it opens at another turn');
  while (await chance.filter({ hasText: 'No Choices' }).count()) await press(before); // nothing to look for there
  const from = await turn();
  const tryIt = p.locator('[data-try]'), lesson = p.locator('.lesson'), none = tryIt.filter({ hasText: 'No Better Line Found' }), t0 = Date.now();
  await press(tryIt);
  await tryIt.filter({ hasText: 'Stop' }).waitFor({ timeout: 5000 });
  await shot(p, name + '-4-looking');
  await lesson.or(none).first().waitFor({ timeout: 600000 });
  const at = await back.count() ? await turn() : 0;
  let got = `turn ${at || from}: none in ${Math.round((Date.now() - t0) / 1000)} s`;
  if (await lesson.count()) {
    got = `turn ${from}: found in ${Math.round((Date.now() - t0) / 1000)} s`;
    await shot(p, name + '-5-line');
    await press(p.locator('.lesson .done'));
    await tryIt.filter({ hasText: 'Show Better Line' }).waitFor({ timeout: 5000 });
    if (await turn() !== from) throw new Error('it comes back to another turn');
  }
  await press(p.locator('.turnback .done'));
  await main.filter({ hasText: 'Find Turning Point' }).waitFor({ timeout: 5000 });
  const words = await log(p);
  clean(words);
  const count = /win chances of (\d+) turns in ([\d.]+) s/.exec(words);
  console.log(`${name}: ${seen.length} turns, their chances in ${count ? count[2] : '?'} s, biggest drop ${worst || 'none'}; ${got}`);
});
