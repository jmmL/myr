/**
 * rowScroll belongs to a board region, which scrolls sideways once its cards no
 * longer fit. A card out of sight must not be a card forgotten, so each end
 * that hides some says how many, in the ask's colour while one of them is
 * attacking or can be chosen. A press moves along; so does a mouse wheel.
 */
export function rowScroll(node: HTMLElement): { destroy: () => void } {
  const row = node.parentElement!;
  const end = (side: -1 | 1) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'more';
    b.dataset.more = side < 0 ? 'left' : 'right';
    b.hidden = true;
    b.addEventListener('click', (e) => {
      e.stopPropagation();
      node.scrollBy({ left: side * node.clientWidth * 0.8, behavior: 'smooth' });
    });
    row.appendChild(b);
    return b;
  };
  const ends = [end(-1), end(1)] as const;

  // Measured from the cards themselves, which answers the same whether or not the row is scrolling yet: were
  // the two states to disagree, the row would flicker between them.
  function overflows(): boolean {
    const items = [...node.children].filter((c) => (c as HTMLElement).offsetWidth > 0 && !c.classList.contains('region-label'));
    if (items.length === 0) return false;
    const style = getComputedStyle(node);
    const need = items[items.length - 1].getBoundingClientRect().right - items[0].getBoundingClientRect().left + parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
    return need > node.clientWidth + 1;
  }

  function update(): void {
    // A card can change size with nothing else about the row changing (its art arriving).
    for (const c of node.children) size.observe(c);
    const seen = node.getBoundingClientRect();
    const scrolls = overflows();
    node.toggleAttribute('data-over', scrolls);
    const hidden: Element[][] = [[], []];
    if (scrolls) {
      for (const item of node.querySelectorAll(':scope > .item, :scope > .cmd-slot:not(:empty)')) {
        const r = item.getBoundingClientRect();
        const middle = r.left + r.width / 2;
        if (middle < seen.left) hidden[0].push(item);
        else if (middle > seen.right) hidden[1].push(item);
      }
    }
    ends.forEach((b, i) => {
      const cards = hidden[i];
      b.hidden = cards.length === 0;
      if (b.hidden) return;
      const n = String(cards.length);
      b.textContent = i === 0 ? `‹ ${n}` : `${n} ›`;
      b.setAttribute('aria-label', `${n} more ${i === 0 ? 'to the left' : 'to the right'}`);
      b.classList.toggle('calls', cards.some((c) => c.querySelector('.card-tile.attacking, .card-tile[data-tone]:not([data-tone=""])')));
      b.style.top = `${node.offsetTop + node.clientHeight / 2}px`;
      b.style.left = `${i === 0 ? node.offsetLeft : node.offsetLeft + node.offsetWidth - b.offsetWidth}px`;
    });
  }

  function wheel(e: WheelEvent): void {
    if (!node.hasAttribute('data-over') || Math.abs(e.deltaY) <= Math.abs(e.deltaX)) return;
    e.preventDefault();
    node.scrollLeft += e.deltaY;
  }

  let frame = 0;
  const later = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(update);
  };
  const size = new ResizeObserver(later);
  size.observe(node);
  const changes = new MutationObserver(later);
  changes.observe(node, { subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'style', 'data-tone', 'data-fit'] });
  node.addEventListener('scroll', later, { passive: true });
  node.addEventListener('wheel', wheel, { passive: false });
  later();
  return {
    destroy() {
      cancelAnimationFrame(frame);
      size.disconnect();
      changes.disconnect();
      node.removeEventListener('scroll', later);
      node.removeEventListener('wheel', wheel);
      ends.forEach((b) => b.remove());
    },
  };
}
