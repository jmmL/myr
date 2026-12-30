// A phone that stored a card with an earlier version of the app: shown as it was while offline, whole once online, and
// every part of it offline afterwards. Scryfall is played by cards.json.
'use strict';
const { test, phone, ready } = require('./lib.js');
const all = require('./cards.json');

test(async ({ browser, url }) => {
  const c = await phone(browser, 'fdn', { serviceWorkers: 'allow' });
  let up = false, slow = false;
  await c.route('https://api.scryfall.com/**', async (r) => {
    if (slow) await new Promise((z) => setTimeout(z, 5000));
    if (!up) return r.abort();
    const asked = r.request().postDataJSON().identifiers.map((i) => i.name);
    const data = all.filter((x) => asked.some((n) => x.name === n || x.card_faces?.some((f) => f.name === n) || x.name.startsWith(n + ' // ')));
    await r.fulfill({ json: { data }, headers: { 'Access-Control-Allow-Origin': '*' } });
  });
  const p = await c.newPage();
  await p.goto(url);
  await ready(p);
  await p.evaluate(() => new Promise((res, rej) => {
    const r = indexedDB.open('webapp', 1);
    r.onsuccess = () => {
      const t = r.result.transaction('cards', 'readwrite');
      t.objectStore('cards').put({ name: 'Brazen Borrower // Petty Theft', card_faces: [{ name: 'Brazen Borrower', oracle_text: 'old' }, { name: 'Petty Theft', oracle_text: 'old too' }] }, 'Brazen Borrower');
      t.oncomplete = res; t.onerror = rej;
    };
  }));
  const ask = (name) => p.evaluate(async (n) => {
    const r = await Promise.race([fetch('/battlesphere/cards/named?exact=' + encodeURIComponent(n)), new Promise((_, no) => setTimeout(() => no(new Error('no answer for ' + n)), 15000))]);
    return { status: r.status, stale: r.headers.get('X-Gorge-Stale'), card: r.ok ? await r.json() : null };
  }, name);
  const want = (what, got, ok) => { if (!ok) throw new Error(what + ': ' + JSON.stringify(got)); };
  let a = await ask('Brazen Borrower');
  want('the old record, offline', a, a.stale === '1' && a.card.oracle_text === 'old');
  a = await ask('Karn Liberated');
  want('an unknown card, offline', a, a.status === 502);
  slow = true;
  a = await ask('Brazen Borrower');
  want('the old record, on a slow connection', a, a.stale === '1');
  slow = false;
  up = true;
  await p.waitForTimeout(6000);
  a = await ask('Brazen Borrower');
  want('renewed', a, !a.stale && a.card.v === 2 && a.card.power === '3' && a.card.faces.length === 2);
  a = await ask('Bruna, the Fading Light');
  want('a meld card', a, !a.stale && a.card.faces[1].name === 'Brisela, Voice of Nightmares');
  a = await ask('Fire // Ice');
  want('a whole card by its two names', a, a.card?.faces.length === 2);
  up = false;
  a = await ask('Petty Theft');
  want('its other part, offline', a, !a.stale && a.card.name === 'Petty Theft' && a.card.mana_cost === '{1}{U}');
  console.log('card records: old ones serve offline and are renewed online, with every part');
});
