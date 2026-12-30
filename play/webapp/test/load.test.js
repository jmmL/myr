// node --test play/webapp/test/load.test.js
// The downloads must survive what a phone's connection and storage do (24 Dec 2026: "TypeError: Load failed" on an
// iPhone, one broken download with no retry and no name).
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { loader } = require('../js/load.js');

const seven = require('node:crypto').createHash('sha256').update(new Uint8Array(10).fill(7)).digest('hex');
const piece = (f, n) => ({ f, n, h: seven });
const manifest = { size: 30, parts: [piece('a.0.bin', 10), piece('a.1.bin', 10), piece('a.2.bin', 10)] };
const reply = (chunks, end) => ({
  ok: true,
  body: { getReader: () => ({ read: async () => (chunks.length ? { done: false, value: chunks.shift() } : end()) }) },
});
const good = () => reply([new Uint8Array(4).fill(7), new Uint8Array(6).fill(7)], async () => ({ done: true }));

function world({ answer, putFails = false, slow }) {
  const stored = new Map(), asked = [], log = [], seen = [];
  globalThis.self = { location: { href: 'https://app.example/x/worker.js' } };
  globalThis.caches = {
    open: async () => ({
      match: async (k) => stored.get(k) && new Response(stored.get(k).slice()),
      put: async (k, r) => { if (putFails) throw new DOMException('full', 'QuotaExceededError'); stored.set(k, new Uint8Array(await r.arrayBuffer())); },
      delete: async (k) => stored.delete(k),
      keys: async () => [...stored.keys()],
    }),
  };
  globalThis.fetch = async (url, o) => {
    const name = new URL(url).pathname.split('/').pop();
    asked.push(name);
    return answer(name, asked.filter((x) => x === name).length, o.signal);
  };
  const load = loader({ log: (s) => log.push(s), progress: (d) => seen.push(d), silence: 100, pause: 1, slow });
  load.expect(30);
  return { load, stored, asked, log, seen };
}

test('a broken download is tried again and the file is named', async () => {
  const w = world({ answer: (name, n) => {
    if (name === 'a.1.bin' && n === 1) return Promise.reject(new TypeError('Load failed'));
    if (name === 'a.2.bin' && n === 1) return reply([new Uint8Array(3)], () => Promise.reject(new TypeError('network connection was lost')));
    return good();
  } });
  const all = await w.load.whole(manifest, '');
  assert.deepStrictEqual([...all], new Array(30).fill(7));
  const failed = w.log.filter((s) => s.startsWith('download '));
  assert.match(failed[0], /a\.1\.bin failed \(try 1 of 5\): TypeError: Load failed/);
  assert.match(failed[1], /a\.2\.bin failed/);
  assert.strictEqual(w.seen.at(-1), 30); // a failed try's bytes are not counted twice
});

test('a download that goes silent, stops short or gets an error page is tried again', async () => {
  const w = world({ answer: (name, n, signal) => {
    if (name === 'a.0.bin' && n === 1) return new Promise((_, rej) => signal.addEventListener('abort', () => rej(new DOMException('aborted', 'AbortError'))));
    if (name === 'a.1.bin' && n === 1) return reply([new Uint8Array(3)], async () => ({ done: true }));
    if (name === 'a.2.bin' && n === 1) return { ok: false, status: 503 };
    return good();
  } });
  await w.load.whole(manifest, '');
  assert.match(w.log.join('\n'), /nothing arrived for 0\.\d s/);
  assert.match(w.log.join('\n'), /stopped at 3 of 10 bytes/);
  assert.match(w.log.join('\n'), /HTTP 503/);
});

test('after giving up, the next start fetches only what is missing', async () => {
  let down = true;
  const w = world({ answer: (name) => (name === 'a.2.bin' && down ? Promise.reject(new TypeError('Load failed')) : good()) });
  await assert.rejects(w.load.whole(manifest, ''), /could not download a\.2\.bin \(TypeError: Load failed\)/);
  down = false;
  w.asked.length = 0;
  await w.load.whole(manifest, '');
  assert.deepStrictEqual(w.asked, ['a.2.bin']);
});

test('storage that refuses a piece does not lose the download', async () => {
  const w = world({ answer: good, putFails: true });
  assert.strictEqual((await w.load.whole(manifest, '')).length, 30);
  assert.match(w.log.join('\n'), /could not keep a\.0\.bin for offline use: QuotaExceededError/);
});

test('a piece that is the right length and the wrong content is refused, wherever it came from', async () => {
  const w = world({ answer: (name, n) => (name === 'a.1.bin' && n === 1 ? reply([new Uint8Array(10).fill(9)], async () => ({ done: true })) : good()) });
  w.stored.set('https://app.example/x/a.0.bin', new Uint8Array(10).fill(1)); // an old version's piece under this name
  const all = await w.load.whole(manifest, '');
  assert.deepStrictEqual([...all], new Array(30).fill(7));
  assert.match(w.log.join('\n'), /stored copy of a\.0\.bin was wrong/);
  assert.match(w.log.join('\n'), /wrong checksum/);
});

test('the copy kept from an older version is dropped, and nothing else', async () => {
  const w = world({ answer: () => good() });
  const old = ['https://app.example/x/a.0.bin?v=abc', 'https://app.example/x/a.1.0123456789ab.bin'];
  for (const k of [...old, 'https://app.example/x/b.0.bin']) w.stored.set(k, new Uint8Array(1));
  await w.load.whole(manifest, '');
  assert.deepStrictEqual(old.filter((k) => w.stored.has(k)), []);
  assert.ok(w.stored.has('https://app.example/x/b.0.bin'));
});

test('a storage step that never answers is given up on, logged, and the download goes on', async () => {
  const w = world({ answer: () => good(), slow: 30 });
  const open = globalThis.caches.open;
  globalThis.caches.open = async () => ({ ...(await open()), put: () => new Promise(() => {}) });
  const all = await w.load.whole(manifest, '');
  assert.deepStrictEqual([...all], new Array(30).fill(7));
  assert.match(w.log.join('\n'), /could not keep a\.0\.bin .*saving: no answer/);
});

test('pieces are read four at a time, and a piece that comes late still lands in its place', async () => {
  const parts = [...Array(10)].map((_, i) => ({ f: 'b.' + i + '.bin', n: 2, h: require('node:crypto').createHash('sha256').update(new Uint8Array(2).fill(i)).digest('hex') }));
  let open = 0, most = 0;
  const w = world({ answer: async (name) => {
    const i = +name.split('.')[1];
    most = Math.max(most, ++open);
    await new Promise((r) => setTimeout(r, 30 - 3 * i));
    open--;
    return reply([new Uint8Array(2).fill(i)], async () => ({ done: true }));
  } });
  const m = { size: 20, parts, files: [['/x', 3, 6], ['/y', 15, 5], ['/no', 10, 2]] };
  assert.deepStrictEqual([...(await w.load.whole(m, ''))], [...Array(20)].map((_, k) => k >> 1));
  assert.strictEqual(most, 4);
  const got = await w.load.some(m, '', (path) => path !== '/no');
  assert.deepStrictEqual(got.map(([path, b]) => [path, ...b]), [['/x', 1, 2, 2, 3, 3, 4], ['/y', 7, 8, 8, 9, 9]]);
});

test('after a piece is given up on, no further piece is begun', async () => {
  const parts = [...Array(12)].map((_, i) => piece('c.' + i + '.bin', 10));
  const w = world({ answer: (name) => (name === 'c.0.bin' ? Promise.reject(new TypeError('Load failed')) : new Promise((r) => setTimeout(() => r(good()), 40))) });
  await assert.rejects(w.load.whole({ size: 120, parts }, ''), /could not download c\.0\.bin/);
  const begun = new Set(w.asked).size;
  await new Promise((r) => setTimeout(r, 120));
  assert.strictEqual(new Set(w.asked).size, begun);
});

test('once a piece is given up on, the ones still coming report no progress over the failure', async () => {
  const w = world({ answer: (name) => (name === 'a.0.bin' ? Promise.reject(new TypeError('Load failed')) : new Promise((r) => setTimeout(() => r(good()), 60))) });
  await assert.rejects(w.load.whole(manifest, ''), /could not download a\.0\.bin/);
  const said = w.seen.length;
  await new Promise((r) => setTimeout(r, 120));
  assert.strictEqual(w.seen.length, said);
});

test('a piece waits longer while others get theirs, and not for ever', async () => {
  const parts = [piece('d.0.bin', 10), piece('d.1.bin', 10)];
  const slowly = () => ({ ok: true, body: { getReader: () => { let n = 0; return { read: () => new Promise((r) => setTimeout(() => r(n++ < 10 ? { done: false, value: new Uint8Array(1).fill(7) } : { done: true }), 40)) }; } } });
  const late = world({ answer: (name) => (name === 'd.0.bin' ? slowly() : new Promise((r) => setTimeout(() => r(good()), 250))) });
  await late.load.whole({ size: 20, parts }, '');
  assert.deepStrictEqual(late.asked, ['d.0.bin', 'd.1.bin']); // 250 ms is over the limit of 100, and it was not asked for again
  const hung = world({ slow: 150, answer: (name, n) => (name === 'd.0.bin' ? slowly() : n === 1 ? new Promise(() => {}) : good()) });
  await hung.load.whole({ size: 20, parts }, '');
  assert.match(hung.log.join('\n'), /d\.1\.bin failed \(try 1 of 5\): Error: nothing arrived for 0\.\d s/);
});

test('the last pieces of a file that got shorter are dropped, and nothing else', async () => {
  const w = world({ answer: () => good() });
  const at = 'https://app.example/x/';
  for (const k of ['a.3.0123456789ab.bin', 'a.12.0123456789ab.bin', 'ab.3.0123456789ab.bin', 'data/a.3.0123456789ab.bin']) w.stored.set(at + k, new Uint8Array(1));
  await w.load.whole(manifest, '');
  assert.deepStrictEqual([...w.stored.keys()].map((k) => k.slice(at.length)).sort(), ['a.0.bin', 'a.1.bin', 'a.2.bin', 'ab.3.0123456789ab.bin', 'data/a.3.0123456789ab.bin']);
});

test('mounted files are all of one time, and a file written later is newer', (t, done) => {
  const { memfs } = require('../js/memfs.js');
  const now = Date.now;
  let clock = 1000;
  Date.now = () => ++clock;
  t.after(() => { Date.now = now; });
  const m = memfs(() => {});
  m.blank('/cards/ir-1.gob.gz', 77); m.put('/cards/cards.lock', new Uint8Array(3)); m.put('/cards/ir-1.img', new Uint8Array(5));
  const stat = (p) => { let s; m.fs.stat(p, (e, x) => { s = x; }); return s; };
  assert.strictEqual(stat('/cards/ir-1.gob.gz').size, 77);
  assert.strictEqual(new Set(['ir-1.gob.gz', 'cards.lock', 'ir-1.img'].map((f) => stat('/cards/' + f).mtimeMs)).size, 1);
  m.fs.open('/cards/new', m.fs.constants.O_CREAT | m.fs.constants.O_WRONLY, 0, () => {});
  assert.ok(stat('/cards/new').mtimeMs > stat('/cards/ir-1.img').mtimeMs);
  done();
});
