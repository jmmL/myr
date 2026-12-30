/**
 * connection says whether the page's stream from the server is down. The
 * browser reconnects by itself; until it has, the page is waiting for the
 * game and not for an opponent, and the action button says so.
 */
export const connection = $state({ lost: false });
