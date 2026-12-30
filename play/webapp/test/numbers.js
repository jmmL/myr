// RULES and DECKS as js/app.js has them.
const src = require('node:fs').readFileSync(`${__dirname}/../js/app.js`, 'utf8');
module.exports = { RULES: +/const RULES = (\d+)/.exec(src)[1], DECKS: Object.fromEntries([.../const DECKS = \{([^}]*)/.exec(src)[1].matchAll(/(\w+): (\d+)/g)].map((m) => [m[1], +m[2]])) };
