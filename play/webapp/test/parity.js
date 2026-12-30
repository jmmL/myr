// node parity.js SET : the bot in this build is offered, and chooses, what the evaluator was offered and chose in the recorded games of
// play/parity, from the start and from saved games (play/aline's TestParity is the same check on the Mac's version).
const fs = require('node:fs'), path = require('node:path');
const { test } = require('./lib.js');
test(async ({ browser, url, args: [set] }) => {
  const p = await (await browser.newContext()).newPage();
  let last = '';
  await p.route('**/report', (r) => { last = r.request().postData(); r.fulfill({ status: 200, body: '' }); });
  await p.route('**/parity-games', (r) => r.fulfill({ status: 200, contentType: 'application/json', body: fs.readFileSync(process.env.PARITY || path.join(__dirname, `../../parity/${set}.json`)) }));
  await p.goto(`${url}?parity=parity-games&report=report&set=${set}&engines=1`);
  for (let i = 0; i < 600 && !/parity holds|failed/.test(last); i++) await p.waitForTimeout(1000);
  const got = last.split('\n').filter((l) => /RESULT|failed/.test(l)).map((l) => l.replace(/^[\d.]+ (RESULT )?/, ''));
  if (!/parity holds/.test(last)) throw new Error(`${set}: ${got.join('\n') || last.split('\n').slice(-6).join('\n')}`);
  console.log(`parity ${got.join('; ')}`);
});
