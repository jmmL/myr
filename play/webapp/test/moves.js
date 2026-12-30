// node moves.js SET ENGINES : the speed test's 120 moves are the ones in expected.json, with one engine and with two.
const { test } = require('./lib.js');
test(async ({ browser, url, args: [set, engines] }) => {
  const p = await (await browser.newContext()).newPage();
  let last = '';
  await p.route('**/report', (r) => { last = r.request().postData(); r.fulfill({ status: 200, body: '' }); });
  await p.goto(`${url}?speedtest&report=report&set=${set}&engines=${engines}`);
  for (let i = 0; i < 400 && !/moves played|failed/.test(last); i++) await p.waitForTimeout(1000);
  const played = /moves played: (\w+)/.exec(last)?.[1], want = require('./expected.json')[set];
  if (played !== want) throw new Error(`${set}, ${engines} engines: moves ${played}, expected ${want}\n${last.split('\n').slice(-5).join('\n')}`);
  if (engines === '2' && !/second engine: in/.test(last)) throw new Error('the second engine was not used');
  console.log(`moves ${set}, ${engines} engine(s): as expected; ${/RESULT searched.*/.exec(last)[0].slice(7)}`);
});
