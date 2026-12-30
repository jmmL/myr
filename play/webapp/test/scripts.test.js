// node --test play/webapp/test/scripts.test.js
// The page's scripts are valid as they are shipped: a name declared twice, as after a merge, stops the whole page at once.
'use strict';
const test = require('node:test');
const { Script } = require('node:vm');
const { readFileSync } = require('node:fs');
const read = (f) => readFileSync(`${__dirname}/../js/${f}`, 'utf8');
for (const [name, files] of [['app.js', ['facts.js', 'app.js']], ['worker.js', ['memfs.js', 'load.js', 'worker.js']], ['sw.js', ['sw.js']], ['corebench.js', ['corebench.js']]]) {
  test(name, () => { new Script(files.map(read).join('')); }); // app.js is one file with facts.js (finish.py)
}
