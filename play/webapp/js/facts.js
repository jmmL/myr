// What the game screen is told about a printed card, from Scryfall's record of it: the same answer as the server's
// (server/gorged/art.go in the engine: facts, faceFacts, asFaces); test/facts.test.js compares the two.
'use strict';
(() => {
  const VERSION = 2; // of a stored record: one without it is older, and holds no loyalty, defense, colours or melded card
  const PRINTED = ['mana_cost', 'type_line', 'oracle_text', 'power', 'toughness', 'loyalty', 'defense', 'colors'];
  const printed = (f, colors) => Object.fromEntries(PRINTED.map((k) => [k, k === 'colors' ? f.colors || colors : f[k]]).filter(([, v]) => v?.length));
  const same = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();
  const faceOf = (c, name) => c.card_faces?.find((f) => same(f.name, name));

  // slim is the part of Scryfall's record that the phone keeps.
  const slim = (c) => {
    const pick = (f) => ({ name: f.name, ...printed(f), colors: f.colors, artist: f.artist, image_uris: f.image_uris && { art_crop: f.image_uris.art_crop } });
    const melded = c.layout === 'meld' && c.all_parts?.find((p) => p.component === 'meld_result' && p.name !== c.name)?.name;
    return { ...pick(c), card_faces: c.card_faces?.map(pick), v: VERSION, ...(melded && { melded }) };
  };

  // facts answers /cards/named for one name. melded is the record of the card this one melds into, printed on its back.
  const facts = (c, name, melded) => {
    const faces = melded ? [c, melded] : c.card_faces || [];
    const out = { v: VERSION, name: c.name, ...printed(c) };
    if (!faces.length) return out;
    const own = faces.find((f) => same(f.name, name));
    const face = own || faces[0];
    // A part is read whole: the record of an adventure or split card joins both ("{2}{R} // {1}{R}").
    const named = { v: VERSION, name: own ? own.name.trim() : c.name, ...(face.type_line || face.oracle_text ? printed(face, c.colors) : printed(c)) };
    const each = new Map();
    for (const f of faces) if (f.name.trim() && !each.has(f.name.trim())) each.set(f.name.trim(), { name: f.name.trim(), ...printed(f, c.colors) });
    return each.size > 1 ? { ...named, faces: [...each.values()] } : named;
  };

  const api = { VERSION, slim, facts, faceOf };
  if (typeof module !== 'undefined') module.exports = api; else self.webappFacts = api;
})();
