// What the browser tests share: a static server for a build, the app's states, and its log.
'use strict';
const fs = require('node:fs'), http = require('node:http'), path = require('node:path');
const { chromium } = require('playwright');
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.wasm': 'application/wasm' };

// serve gives site() under /battlesphere/ on a free port; site is asked at each request, so a test can replace it. A list of
// folders is one site: the first that has the file gives it.
const serve = (site) => new Promise((res) => {
  const s = http.createServer((q, r) => {
    const p = decodeURIComponent(new URL(q.url, 'http://x').pathname).replace(/^\/battlesphere\//, '');
    const at = [].concat(site()).find((d) => fs.existsSync(path.join(d, p || 'index.html'))) || '/none', f = path.join(at, p || 'index.html');
    if (!f.startsWith(at) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) { r.writeHead(404); return r.end(); }
    r.writeHead(200, { 'Content-Type': TYPES[path.extname(f)] || 'application/octet-stream' });
    fs.createReadStream(f).pipe(r);
  }).listen(0, '127.0.0.1', () => res({ url: `http://127.0.0.1:${s.address().port}/battlesphere/`, stop: () => { s.closeAllConnections(); s.close(); } }));
});
const PHONE = { viewport: { width: 402, height: 778 }, hasTouch: true, isMobile: true };
const DESKTOP = { viewport: { width: 1440, height: 900 }, hasTouch: false, isMobile: false };
// Tracks requestAnimationFrame callbacks per 1-second bucket so tests can catch layout/effect storms.
const rafWatchScript = () => {
  if (window.__rafWatchInstalled) return;
  window.__rafWatchInstalled = true;
  window.__rafTotal = 0;
  window.__rafPeak = 0;
  let bucket = Math.floor(performance.now() / 1000);
  let count = 0;
  const orig = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = (cb) => {
    const now = Math.floor(performance.now() / 1000);
    if (now !== bucket) { bucket = now; count = 0; }
    count += 1;
    window.__rafTotal += 1;
    if (count > window.__rafPeak) window.__rafPeak = count;
    return orig(cb);
  };
};
const phone = async (browser, set, more) => {
  const c = await browser.newContext({ ...PHONE, ...more });
  await c.addInitScript(rafWatchScript);
  await c.addInitScript((s) => localStorage.getItem('webapp.settings') || localStorage.setItem('webapp.settings', JSON.stringify({ set: s, limit: 0 })), set);
  return c;
};
const desktop = async (browser, set, more) => {
  const c = await browser.newContext({ ...DESKTOP, ...more });
  await c.addInitScript(rafWatchScript);
  await c.addInitScript((s) => localStorage.getItem('webapp.settings') || localStorage.setItem('webapp.settings', JSON.stringify({ set: s, limit: 0 })), set);
  return c;
};
const assertNoRafStorm = async (p, limit = 600) => {
  const stats = await p.evaluate(() => ({ peak: window.__rafPeak || 0, total: window.__rafTotal || 0 }));
  if (stats.peak >= limit) throw new Error(`rAF storm detected: peak ${stats.peak}/s (limit ${limit}), total ${stats.total}`);
  return stats;
};
const ready = (p) => p.waitForSelector('#wa-splash', { state: 'hidden', timeout: 300000 });
const log = (p) => p.evaluate(() => {
  [...document.querySelectorAll('#wa-panel button')].find((x) => /Cop|Select/.test(x.textContent)).click();
  return document.querySelector('#wa-panel textarea').value;
});
const shot = (p, name) => p.screenshot({ path: path.join(process.env.SHOTS || '.', name + '.png') });
// finish presses the screen's own buttons (player.js) until the game is over, and returns what it did.
const finish = async (p, ms = 500000) => {
  await p.addScriptTag({ content: fs.readFileSync(path.join(__dirname, 'player.js'), 'utf8') });
  await p.evaluate(() => __play());
  for (const t0 = Date.now(); Date.now() - t0 < ms;) {
    await p.waitForTimeout(1000);
    const s = await p.evaluate(() => __st);
    if (s.over) return s;
    if (s.stuck) throw new Error('stuck: ' + JSON.stringify(s));
  }
  throw new Error('the game did not end: ' + JSON.stringify(await p.evaluate(() => __st)));
};
const clean = (text) => { // what no log may hold
  const bad = text.split('\n').filter((l) => /panic|page error|WRONG|replay stopped|failed: /.test(l));
  if (bad.length) throw new Error('in the log: ' + bad.slice(0, 5).join(' | '));
};
// test runs fn with a browser and a build's server; a throw is a failure.
const macChrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const launchOpts = () => {
  if (process.env.CHROME_PATH) return { executablePath: process.env.CHROME_PATH };
  if (!fs.existsSync(chromium.executablePath()) && fs.existsSync(macChrome)) return { executablePath: macChrome };
  return {};
};
const test = (fn) => (async () => {
  const b = await chromium.launch(launchOpts());
  let dir = process.env.BUILD;
  const s = await serve(() => dir);
  try { await fn({ browser: b, url: s.url, use: (d) => { dir = d; }, args: process.argv.slice(2) }); } finally { await b.close(); s.stop(); }
})().then(() => process.exit(0), (e) => { console.log('FAILED ' + e.message); process.exit(1); });
module.exports = { test, phone, desktop, ready, log, shot, finish, clean, assertNoRafStorm };
