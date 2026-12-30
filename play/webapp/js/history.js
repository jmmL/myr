// The history of finished games, kept in the browser's own storage on this device. Nothing here is sent anywhere.
// A game is a line of facts (what the History page counts) and its record: how it was made, every answer, and the events,
// as the Mac's server writes them to data-aline/<table>/1.{json,intents,events}. A lesson is what one search for a turning
// point found or didn't, with the positions it shows, so that it can be opened again without another search.
'use strict';
(() => {
  const FORMAT = 1;
  const rows = (text) => text.split('\n').filter(Boolean).map((l) => JSON.parse(l));

  // facts reads a record. The person's seat is `me`. Seat 0 is left out of an event, as the server writes them.
  const KIND = { turn: 9, lost: 18 }; // engine/events: a turn begins, a player has lost
  const facts = ({ json, intents, events }) => {
    const m = JSON.parse(json), ev = rows(events), said = rows(intents);
    const me = Math.max(0, m.seats.findIndex((s) => s.human)), seat = (x) => x.player || 0;
    const asked = new Set(ev.filter((e) => e.text === 'mulligan').map((e) => e.seq));
    // Up to the hand a player keeps (choice 0): which cards then go to the bottom is asked under the same name.
    const again = (p) => said.filter((i) => asked.has(i.seq) && seat(i) === p).findIndex((i) => !i.choices?.[0]);
    const lost = ev.find((e) => e.kind === KIND.lost && e.text === 'conceded');
    const first = ev.find((e) => e.kind === KIND.turn);
    return {
      result: m.winner === null || m.winner === undefined ? 'draw' : m.winner === me ? 'won' : 'lost',
      conceded: !!lost && seat(lost) === me, onPlay: !!first && seat(first) === me, turns: m.turns,
      mulligans: Math.max(0, again(me)), botMulligans: Math.max(0, again(1 - me)),
      deck: m.seats[me].deck_id || m.seats[me].deck, botDeck: m.seats[1 - me].deck_id || m.seats[1 - me].deck, bot: m.bot_policy,
    };
  };

  // merge adds an answer about a lesson to what is known of it: ?have=N answers hold only the better line's steps after the first N.
  const merge = (old, answer, have) => {
    if (answer.state !== 'found' && answer.state !== 'none') return old;
    const l = answer.lesson;
    if (!l) return old?.lines ? old : { state: 'none', more: !!answer.more }; // a second search does not undo what one found
    if (!have) return { state: 'found', more: !!answer.more, lines: l };
    if (!old?.lines || old.lines.best.length < have) return old; // steps are missing between the two
    return { state: 'found', more: !!answer.more, lines: { ...old.lines, best: [...old.lines.best.slice(0, have), ...l.best] } };
  };
  // gist is a lesson in words and numbers, without its positions.
  const gist = ({ state, more, lines }) => {
    const says = (steps) => steps.filter((s) => s.say.length).map((s) => ({ seat: s.seat, say: s.say }));
    return { state, more, ...(lines && { onTurn: lines.turn, ownWin: lines.own_win, bestWin: lines.best_win, own: says(lines.own), best: says(lines.best) }) };
  };

  const pack = async (text) => {
    if (typeof CompressionStream === 'undefined') return { text };
    return { gz: new Uint8Array(await new Response(new Blob([text]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer()) };
  };
  const unpack = ({ text, gz }) => (gz ? new Response(new Blob([gz]).stream().pipeThrough(new DecompressionStream('gzip'))).text() : text);

  // A database of its own: the one with the card records can be cleared or changed without touching the games.
  let dbp;
  const open = () => (dbp ||= new Promise((res, rej) => {
    const r = indexedDB.open('battlesphere.history', 1);
    r.onupgradeneeded = () => {
      for (const s of ['games', 'records']) r.result.createObjectStore(s, { keyPath: 'id' });
      for (const s of ['lessons', 'positions']) r.result.createObjectStore(s, { keyPath: ['game', 'turn'] });
    };
    r.onsuccess = () => {
      r.result.onclose = () => { dbp = null; };
      r.result.onversionchange = () => { dbp = null; r.result.close(); };
      res(r.result);
    };
    r.onerror = () => { dbp = null; rej(r.error); };
  }));
  // An iPhone can close the database of a page in the background without a word: what fails is tried once more on a new
  // connection. Every write puts a whole row by its id, so twice is the same as once.
  const tx = (...a) => once(...a).catch(() => { dbp?.then((d) => d.close(), () => {}); dbp = null; return once(...a); });
  const once = async (stores, mode, fn) => {
    const t = (await open()).transaction(stores, mode);
    const r = fn(...stores.map((s) => t.objectStore(s)));
    return new Promise((res, rej) => { t.oncomplete = () => res(r?.result); t.onerror = t.onabort = () => rej(t.error); });
  };

  const history = {
    // add keeps a finished game. about: id, set, started, and what played (the page knows these).
    async add(about, record) {
      const row = { format: FORMAT, ...about, ...facts(record) };
      const packed = await pack(JSON.stringify(record));
      await tx(['games', 'records'], 'readwrite', (g, r) => { r.put({ id: row.id, ...packed }); g.put(row); });
      return row;
    },
    // addLesson keeps what a search found. turn: the one asked for, 0 for a search of the whole game; onTurn: the lesson's.
    async addLesson(game, turn, lesson, about) {
      const row = { format: FORMAT, game, turn, ...about, ...gist(lesson) };
      const packed = lesson.lines && await pack(JSON.stringify(lesson.lines));
      await tx(['lessons', 'positions'], 'readwrite', (l, p) => { l.put(row); if (packed) p.put({ game, turn, ...packed }); });
      return row;
    },
    games: () => tx(['games'], 'readonly', (s) => s.getAll()),
    lessons: () => tx(['lessons'], 'readonly', (s) => s.getAll()),
    // lines are a kept lesson's own, with the board at each step.
    lines: async (game, turn) => { const x = await tx(['positions'], 'readonly', (s) => s.get([game, turn])); return x ? JSON.parse(await unpack(x)) : null; },
    count: () => tx(['games'], 'readonly', (s) => s.count()),
    // file is everything, as the parts of a JSON file, made game by game: import can tell games apart by their ids.
    async file() {
      const [games, lessons] = [await history.games(), await history.lessons()];
      const parts = [JSON.stringify({ battlesphere: 'history', format: FORMAT }).slice(0, -1) + ',"games":['];
      const one = async (store, key) => { const x = await tx([store], 'readonly', (s) => s.get(key)); return x ? Promise.resolve(unpack(x)).catch(() => 'null') : 'null'; }; // one that can't be read doesn't stop the rest
      for (const [i, g] of games.entries()) {
        const mine = [];
        for (const l of lessons.filter((x) => x.game === g.id)) mine.push(JSON.stringify(l).slice(0, -1) + ',"lines":' + await one('positions', [l.game, l.turn]) + '}');
        parts.push(new Blob([(i ? ',\n' : '\n') + JSON.stringify(g).slice(0, -1) + ',"record":' + await one('records', g.id) + ',"lessons":[' + mine.join(',') + ']}']));
      }
      return [...parts, ']}\n'];
    },
  };
  if (typeof module !== 'undefined') module.exports = { facts, merge, gist };
  else self.gameHistory = { ...history, merge };
})();
