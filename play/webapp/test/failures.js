// The settings, their tests and the log can be reached while the app loads, when the app does not start, when the engine dies in a game, and on the resume screen.
const { test, phone, ready, shot } = require('./lib.js');
test(async ({ browser, url }) => {
  const reach = async (p) => { await p.locator('#wa-gear').tap({ timeout: 5000 }); await p.locator('#wa-panel').waitFor({ timeout: 3000 }); await p.locator('#wa-panel button', { hasText: 'Copy log' }).tap(); };
  // A test that is started while the app still downloads says so at once.
  let c = await phone(browser, 'fdn'), p = await c.newPage();
  await c.route(/\.bin$/, (r) => setTimeout(() => r.continue().catch(() => {}), 400)); await p.goto(url);
  await p.locator('#wa-gear').tap({ timeout: 5000 }); await p.locator('#wa-panel button', { hasText: 'Turning point test' }).tap();
  await p.locator('#wa-panel .wa-note', { hasText: /^(Starting|Checking|Loading)/ }).waitFor({ timeout: 1000 });
  await p.locator('#wa-panel .wa-note', { hasText: /^Loading \d+%$/ }).waitFor({ timeout: 10000 }); await shot(p, 'test-while-loading'); await c.close();
  c = await phone(browser, 'fdn'); p = await c.newPage();
  await c.route(/kern\.wasm/, (r) => r.abort()); await p.goto(url);
  await p.getByText(/Something went wrong/).waitFor({ timeout: 200000 }); await shot(p, 'failed-start'); await reach(p); await c.close();
  c = await phone(browser, 'fdn'); p = await c.newPage(); await p.goto(url); await ready(p);
  await p.getByRole('button', { name: 'Start Game' }).tap(); await p.getByRole('button', { name: /Keep/ }).tap({ timeout: 60000 }); await p.waitForTimeout(5000);
  if (await p.locator('#wa-gear').isVisible()) throw new Error('the settings button covers the table');
  await p.workers().find((x) => /worker\.js/.test(x.url())).evaluate(() => { setTimeout(() => { throw new Error('killed by test'); }); });
  await p.getByText(/Something went wrong/).waitFor({ timeout: 20000 }); await reach(p);
  await p.goto(url); await p.locator('#wa-resume').waitFor({ timeout: 200000 }); await p.waitForTimeout(500); await reach(p);
  console.log('failures: settings and log within reach while loading, on a failed start, a dead engine and the resume screen');
});
