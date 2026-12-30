// node lesson.js SET WxH : lose a game offline, look for its turning point, stop, look again and step through the lesson to its end.
const { test, phone, desktop, ready, log, shot, finish, clean } = require('./lib.js');
test(async ({ browser, url, args: [set, size] }) => {
  const [width, height] = size.split('x').map(Number), name = `lesson-${set}-${size}`, big = width >= 1024;
  const c = big ? await desktop(browser, set, { viewport: { width, height } }) : await phone(browser, set, { viewport: { width, height }, deviceScaleFactor: 2 });
  const press = (loc) => (big ? loc.click() : loc.tap());
  let p = await c.newPage();
  await p.goto(url); await ready(p); await p.waitForTimeout(1500);
  await c.setOffline(true);
  await press(p.getByRole('button', { name: 'Start Game' }));
  for (let i = 0; await finish(p), !await p.getByText('You Lost').count(); i++) { // the presses are at random, so most games are lost
    if (i === 4) throw new Error('five games and none lost');
    await press(p.getByRole('button', { name: /New Game/ }).first());
    await p.getByRole('button', { name: /Keep/ }).waitFor({ timeout: 60000 });
  }
  const find = p.locator('[data-lesson]').first(), note = p.locator('[data-lesson-note]').first();
  await note.filter({ hasText: /^Takes / }).waitFor({ timeout: 60000 });
  const takes = await note.innerText();
  await shot(p, name + '-1-before');
  await press(find);
  await note.filter({ hasText: /%/ }).waitFor({ timeout: 120000 });
  await shot(p, name + '-2-looking');
  await press(find.filter({ hasText: 'Stop' }));
  await find.filter({ hasText: 'Find Turning Point' }).waitFor({ timeout: 5000 });
  const t0 = Date.now();
  await press(find);
  const lesson = p.locator('.lesson'), none = find.filter({ hasText: 'No Better Line Found' });
  const harder = find.filter({ hasText: 'Look Harder' });
  await lesson.or(none).or(harder).first().waitFor({ timeout: 900000 });
  let first = '';
  if (await harder.count()) {
    first = `nothing so far after ${Math.round((Date.now() - t0) / 1000)} s, `;
    await shot(p, name + '-3-paused');
    await press(harder);
    await lesson.or(none).first().waitFor({ timeout: 900000 });
  }
  let got = `none in ${Math.round((Date.now() - t0) / 1000)} s`;
  if (await lesson.count()) {
    await shot(p, name + '-3-lesson');
    got = `found in ${Math.round((Date.now() - t0) / 1000)} s`;
    const next = p.locator('.lesson .next');
    let steps = 0, waited = false;
    for (const end = Date.now() + 600000; !await p.locator('.lesson .say .result').count() || await lesson.getAttribute('data-line') === 'own';) {
      if (Date.now() > end) throw new Error(`the better line did not end after ${steps} steps`);
      if (await next.isEnabled()) { await press(next); steps++; } else {
        if (!waited) { waited = true; await shot(p, name + '-4-playing-on'); }
        await p.waitForTimeout(300);
      }
    }
    await shot(p, name + '-5-end');
    got += `, ${steps} steps`;
    await press(p.locator('.lesson .done'));
  }
  // What the search found is kept with the game, with the positions of a lesson.
  const kept = await p.evaluate(async () => JSON.parse(await new Blob(await gameHistory.file()).text()).games.flatMap((g) => g.lessons));
  const l = kept[0], found = /^found/.test(got);
  if (kept.length !== 1 || l.state !== (found ? 'found' : 'none') || l.more || (found && !(l.lines?.best.length > 1 && l.best.length && l.bestWin > l.ownWin && l.lines.best.at(-1).view.over))) {
    throw new Error('kept of the lesson: ' + JSON.stringify(kept.map(({ lines, ...x }) => ({ ...x, steps: lines && [lines.own.length, lines.best.length] }))));
  }
  clean(await log(p));
  // It opens again from the History page, without another search, after the page has been closed.
  await p.close();
  p = await c.newPage(); await p.goto(url); await ready(p);
  await press(p.getByRole('link', { name: 'History' }));
  await p.locator('.history li').first().waitFor({ timeout: 10000 });
  await shot(p, name + '-6-history');
  const again = p.locator('.history li button');
  if (await again.count() !== (found ? 1 : 0)) throw new Error('turning points on the History page: ' + await again.count());
  if (found) {
    await press(again);
    await p.locator('.lesson').waitFor({ timeout: 10000 });
    await press(p.locator('.lesson .next'));
    await shot(p, name + '-7-again');
    await press(p.locator('.lesson .done'));
    await p.locator('.lesson').waitFor({ state: 'detached', timeout: 5000 });
  }
  clean(await log(p));
  console.log(`${name}: ${takes}; ${first}${got}`);
});
