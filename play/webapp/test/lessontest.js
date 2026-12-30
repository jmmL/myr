// node lessontest.js SET [none] : the recorded lost game's turning point (Settings, Turning point test) is found, and its better line is played to the
// end. none: the game without a lesson pauses with nothing found, and goes on to the end of the search.
const { test } = require('./lib.js');
test(async ({ browser, url, args: [set, none] }) => {
  const p = await (await browser.newContext()).newPage();
  let last = '';
  await p.route('**/report', (r) => { last = r.request().postData(); r.fulfill({ status: 200, body: '' }); });
  await p.goto(`${url}?lessontest&report=report&set=${set}${none ? '&game=none' : ''}`);
  for (let i = 0; i < 900 && !/lesson test finished|failed/.test(last); i++) await p.waitForTimeout(1000);
  const got = last.split('\n').filter((l) => /RESULT/.test(l)).map((l) => l.replace(/^[\d.]+ RESULT /, ''));
  const want = none ? [/^lesson none so far/, /^lesson none in/] : [/^lesson found/, /^played out.*over true/];
  if (!want.every((w) => got.some((l) => w.test(l)))) { // the last lines, and what a crash began with
    const l = last.split('\n'), at = l.findIndex((x) => /panic: |fatal error: |goroutine \d+ .*running/.test(x));
    throw new Error(`${set}: ${(at < 0 ? [] : l.slice(at, at + 30)).concat(l.slice(-6)).join('\n')}`);
  }
  console.log(`turning point test ${set}${none ? ' (none)' : ''}: ${got.join('; ')}`);
});
