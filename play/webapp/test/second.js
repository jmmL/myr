// The second engine on the page: tabs, reloads, the crash mark, and its death half way. Needs Playwright and a built copy
// (run.js). The moves played must be the usual ones.
const { test } = require('./lib.js');
test(async ({ browser: b, url: U }) => {
  const log = (p) => p.evaluate(() => { [...document.querySelectorAll('#wa-panel button')].find((x) => /Cop|Select/.test(x.textContent)).click(); return document.querySelector('#wa-panel textarea').value; });
  const until = async (p, re, n = 400) => { for (let i = 0; i < n; i++) { const t = await log(p).catch(() => ''); if (re.test(t)) return t; await p.waitForTimeout(500); } throw new Error('no ' + re + '\n' + (await log(p)).split('\n').slice(-6).join('\n')); };
  const st = (p) => p.evaluate(() => [localStorage.getItem('webapp.second'), JSON.parse(localStorage.getItem('webapp.settings') || '{}').second]);
  const is = async (p, what, mark, setting) => { const got = await st(p); if (got[0] !== mark || got[1] !== setting) throw new Error(`${what}: mark ${got[0]}, setting ${got[1]}`); };
  const c = await b.newContext(); let p = await c.newPage();
  await p.goto(U); await until(p, /second engine: up/); await is(p, 'up', '1', undefined);
  const q = await c.newPage(); await q.goto(U); await until(q, /another tab has one/); await q.close();
  await p.reload(); await until(p, /second engine: up/); await is(p, 'after a reload', '1', undefined);
  await p.goto('about:blank'); await p.goto(U + 'LICENSE-gorge.txt');
  if (await p.evaluate(() => localStorage.getItem('webapp.second'))) throw new Error('leaving the page left the mark');
  await p.evaluate(() => localStorage.setItem('webapp.second', '1')); await p.goto(U); await until(p, /probably for lack of memory/); await is(p, 'after a crash', null, 'off');
  await c.close();
  p = await (await b.newContext()).newPage();
  await p.goto(U + '?speedtest&set=mh3'); await until(p, /move 60 of/);
  const w = p.workers().filter((x) => /worker\.js/.test(x.url()));
  await w[w.length - 1].evaluate(() => { setTimeout(() => { throw new Error('killed by test'); }); });
  const played = /moves played: (\w+)/.exec(await until(p, /moves played/))[1], want = require('./expected.json').mh3;
  if (played !== want) throw new Error(`the second engine died and the moves were ${played}, not ${want}`);
  await is(p, 'after its death', null, 'on');
  console.log('second engine: one tab has it, reloads keep it, a crash turns it off, and its death changes no move');
});
