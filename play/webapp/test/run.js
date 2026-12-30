// The browser tests, two at a time. BUILD: the build; OLD: the release that is out ('': no update test); SHOTS: for pictures.
const { spawn } = require('node:child_process');
const jobs = [['parity', 'fdn'], ['parity', 'mh3'], ['moves', 'fdn', '2'], ['moves', 'mh3', '1'], ['moves', 'fdn', '1'], ['moves', 'mh3', '2'], ['game', 'fdn', '402x778'],
  ['game', 'mh3', '778x402'], ['game', 'mh3', '402x778'], ['game', 'mh3', '1440x900'], ['second'], ['failures'], ['cards'], ['older'], ['lobby', 'fdn'], ['lobby', 'mh3'], ['restart'], ['history'], ['lesson', 'fdn', '402x778'], ['lesson', 'mh3', '1440x900'], ['turns', 'fdn', '402x778'], ['turns', 'mh3', '778x402'], ['turns', 'mh3', '1440x900'], ['lessontest', 'fdn'], ['lessontest', 'mh3'], ['lessontest', 'fdn', 'none'], ['lessontest', 'mh3', 'none'], ...(process.env.OLD ? [['update', 'fdn'], ['update', 'mh3']] : [])]
  .filter(([n]) => !process.argv[2] || process.argv.slice(2).includes(n));
let bad = 0;
const next = () => new Promise((done) => {
  const j = jobs.shift();
  if (!j) return done();
  const p = spawn(process.execPath, [`${__dirname}/${j[0]}.js`, ...j.slice(1)], { stdio: ['ignore', 'pipe', 'pipe'] });
  let out = '';
  p.stdout.on('data', (d) => { out += d; }); p.stderr.on('data', (d) => { out += d; });
  p.on('close', (code) => { bad += code !== 0; console.log((code ? `FAIL ${j.join(' ')}: ` : 'ok   ') + out.trim()); next().then(done); });
});
if (!process.env.OLD) console.log('no release to update from: the update tests are left out');
Promise.all([next(), next()]).then(() => process.exit(bad ? 1 : 0));
