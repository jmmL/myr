// Runs in the page: plays by pressing the screen's own buttons, at random, until the game is over.
window.__say = []; window.__st = { clicks: 0, cards: 0, prompts: 0, attacks: 0 };
window.__play = () => {
  let seed = 7; const rnd = (n) => (seed = (seed * 48271) % 2147483647) % n;
  const vis = (e) => e.isConnected && !e.disabled && e.getClientRects().length > 0;
  const q = (s) => [...document.querySelectorAll(s)].filter(vis);
  let last = '', stuck = 0, run = 0;
  const step = () => {
    const S = window.__st, says = document.body.innerText;
    const over = says.match(/You (Won|Lost)|Game Over/) || says.match(/\bDraw\b/); // the desktop has a step named Draw
    if (over && q('button').some((b) => /New Game/.test(b.textContent))) { S.over = over[0]; return; }
    const press = (e, k) => { S[k] = (S[k] || 0) + 1; S.clicks++; e.click(); };
    const lim = (a) => a[rnd(a.length)];
    let x;
    const text = document.body.innerText; if (text === last) stuck++; else stuck = 0; last = text;
    if (stuck > 400) { S.stuck = [...q('button')].map((b) => b.textContent.trim().slice(0, 30)).join('|') + ' @@ ' + text.slice(0, 500); return; }
    if ((x = q('.choice.keep')).length) press(x[0], 'keep');
    else if ((x = q('[data-pay-rest]')).length) press(x[0], 'pay');
    else if (q('[data-attack-all]').length && rnd(3)) { press(q('[data-attack-all]')[0], 'attacks'); }
    else if ((x = q('[data-submit]')).length) press(x[0], 'submit');
    else if ((x = q('[data-dock] [data-option],.prompt [data-option],[data-options] [data-option]').filter((e) => !e.matches('.option') && e.getAttribute('aria-pressed') !== 'true')).length) press(lim(x), 'prompts');
    else if ((x = q('.face[data-tone=offered]' + (q('[data-pass-action]').length ? '' : ',.face[data-tone=initiative]:not([data-selected]):not([aria-pressed=true]),.card-tile[data-tone=initiative]:not([data-selected])'))).length && ++run % 6 && (rnd(8) || !q('[data-pass-action]').length)) { press(lim(x), 'cards'); }
    else if (run % 6 === 0 && !q('[data-pass-action]').length && (x = q('[role=dialog] button,[role=menu] button,[role=menuitem]').filter((b) => !b.closest('#wa-panel'))).length) press(lim(x), 'menu');
    else if ((x = q('[data-no-attack],[data-no-blocks]')).length) press(x[0], 'none');
    else if ((x = q('[data-pass-action]')).length) press(x[0], 'pass');
    else if (stuck > 60 && (x = q('.option,[data-option]')).length) press(lim(x), 'other');
    setTimeout(step, 120);
  };
  step();
};
