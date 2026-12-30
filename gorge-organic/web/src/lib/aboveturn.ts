/**
 * aboveTurn stands a whole card on the turn steps, in the other player's half:
 * there it covers no button, no card in hand and nothing of the player's own.
 * The words are never cut: where the room is short the picture gives way first,
 * then the card grows wider, and last of all it reaches down past the line
 * (presses go through it). A phone has its own layout in the stylesheet.
 */
export function aboveTurn(node: HTMLElement, _view: unknown) {
  const GAP = 8;
  const WIDEST = 280;
  const NARROWEST = 220;
  const LEAST_ART = 48;
  let frame = 0;

  function place(): void {
    const strip = document.querySelector('[data-centre-strip]');
    const box = node.offsetParent;
    const face = node.querySelector<HTMLElement>('.card-face');
    if (strip === null || box === null || face === null || document.documentElement.dataset.form !== 'desk') return;
    const turn = strip.getBoundingClientRect();
    const outer = box.getBoundingClientRect();
    const room = turn.top - outer.top - 2 * GAP;
    // The picture's height at a width, with what is over the room taken off it.
    function shape(width: number): void {
      const full = Math.round((width * 400) / 626);
      node.style.setProperty('--face-w', `${width}px`);
      node.style.setProperty('--art-h', `${full}px`);
      const over = node.offsetHeight - room;
      if (over > 0) node.style.setProperty('--art-h', `${Math.round(Math.max(LEAST_ART, full - over))}px`);
    }
    shape(Math.round(Math.min(WIDEST, Math.max(NARROWEST, (room * 63) / 88))));
    if (node.offsetHeight > room) shape(WIDEST);
    const bottom = node.offsetHeight > room ? Math.max(GAP, outer.height - GAP - node.offsetHeight) : outer.bottom - turn.top + GAP;
    node.style.setProperty('--card-bottom', `${Math.round(bottom)}px`);
    // Where it must reach past the line, it stands left of Undo and the cog.
    node.style.setProperty('--card-right', node.offsetHeight > room ? '10rem' : '2.25rem');
  }

  function soon(): void {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(place);
  }

  place();
  const size = new ResizeObserver(soon);
  if (node.offsetParent) size.observe(node.offsetParent);
  const strip = document.querySelector('[data-centre-strip]');
  if (strip) size.observe(strip);
  // The card's words arrive after it does.
  const words = new MutationObserver(soon);
  words.observe(node, { childList: true, subtree: true, characterData: true });
  // The line can be dragged up and down.
  window.addEventListener('pointerup', soon);
  return {
    // At once, so that a card flying in reads where this one is, and again when it has settled.
    update: () => {
      place();
      soon();
    },
    destroy: () => {
      cancelAnimationFrame(frame);
      size.disconnect();
      words.disconnect();
      window.removeEventListener('pointerup', soon);
    },
  };
}
