/** portal moves a node to <body>, so no ancestor can clip it, cover it or become its containing block. */
export function portal(node: HTMLElement): { destroy: () => void } {
  document.body.appendChild(node);
  return { destroy: () => node.remove() };
}
