import { withBase, withoutBase } from './basepath';
import { initSeatContext } from './seat';

export type Route =
  | { kind: 'overview' }
  | { kind: 'history' }
  | { kind: 'table'; table: string }
  | { kind: 'match'; table: string; match: number }
  | { kind: 'newEvent' }
  | { kind: 'event'; event: string }
  | { kind: 'notfound' };

export function parseRoute(path: string): Route {
  const pathname = withoutBase(path);
  if (pathname === '/') return { kind: 'overview' };
  if (pathname === '/history' || pathname === '/history/') return { kind: 'history' };
  // Draft events: /events/new creates a pod, /e/{id} is the event page.
  // The seat credentials ride the query (?seat=&token=), never the path, so
  // the route is the same for every viewer of one event.
  if (pathname === '/events/new' || pathname === '/events/new/') return { kind: 'newEvent' };
  const e = pathname.match(/^\/e\/([^/]+)\/?$/);
  if (e) return { kind: 'event', event: decodeURIComponent(e[1]) };
  const m = pathname.match(/^\/t\/([^/]+)(?:\/m\/(\d+))?$/);
  if (!m) return { kind: 'notfound' };
  const table = decodeURIComponent(m[1]);
  if (m[2] === undefined) return { kind: 'table', table };
  return { kind: 'match', table, match: Number(m[2]) };
}

export function href(r: Route): string {
  switch (r.kind) {
    case 'overview': return '/';
    case 'history': return '/history';
    case 'table': return `/t/${encodeURIComponent(r.table)}`;
    case 'match': return `/t/${encodeURIComponent(r.table)}/m/${r.match}`;
    case 'newEvent': return '/events/new';
    case 'event': return `/e/${encodeURIComponent(r.event)}`;
    case 'notfound': return '/';
  }
}

/** navigate pushes a route and notifies App via popstate. */
export function navigate(r: Route): void {
  navigateTo(href(r));
}

/**
 * navigateTo pushes a same-origin path that may carry a query (an event
 * invite's `/e/{id}?seat=N&token=T`) and notifies App via popstate, so the
 * new route mounts without a page load and reads its own query.
 */
export function navigateTo(path: string): void {
  history.pushState(null, '', withBase(path));
  dispatchEvent(new PopStateEvent('popstate'));
}

/**
 * goJoin takes the player to a join path. The web version of Battlesphere runs the game server inside the page and says so
 * with <meta name="gorge-in-page">: loading the page again would end the server, so there the route changes in place (and
 * that version's page script reopens the event stream under the new seat). Everywhere else the page is loaded afresh.
 */
export function goJoin(join: string): void {
  if (!document.querySelector('meta[name="gorge-in-page"]')) {
    window.location.href = join;
    return;
  }
  const u = new URL(join, location.origin);
  const path = withoutBase(u.pathname);
  initSeatContext(u.search, path);
  navigateTo(path + u.search);
}
