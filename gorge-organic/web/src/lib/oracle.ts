/**
 * oracle resolves an exact card name to its printed facts — oracle text,
 * mana cost, type line, printed power/toughness — from an EXTERNAL catalog.
 *
 * gorge itself compiles no card text onto the wire from Forge's GPL-3.0
 * scripts; the text comes from a catalog chosen by the EMBEDDING page and
 * named by its <meta name="gorge-cards" content="…"> tag, exactly the way
 * basepath.ts reads <meta name="gorge-base"> — read ONCE at startup, needs
 * no script tag (strict CSP), no build-time config.
 *
 * The tag's PRESENCE opts in, its content names the catalog: a URL names
 * that catalog; EMPTY content names the SAME-ORIGIN catalog (gorged itself
 * serves one at /cards/named — see cmd/gorged/art.go — and injects the tag
 * into the served index.html). Presence is the bit because normalize("/")
 * is "" and "" is indistinguishable from "no tag" in the string alone — the
 * empty base must still issue a request. No tag at all stays the
 * no-request default: an embedding that ships no catalog (the local
 * fixture, a bare embedder) resolves null immediately, which is the honest
 * answer, not an error.
 */

import { safeStorage } from './storage';

/** OracleFace is what is printed on one face of a card. */
export interface OracleFace {
  name: string;
  mana_cost?: string;
  type_line?: string;
  oracle_text?: string;
  power?: string;
  toughness?: string;
  loyalty?: string;
  defense?: string;
  colors?: string[];
}

export interface OracleCard extends OracleFace {
  /** Every face of a card with more than one (two-faced, adventure, omen, split, room...), in printed order, this one included. */
  faces?: OracleFace[];
}

/** face keeps the published fields; a catalog may send more (art URLs, set data). */
function face(j: OracleFace): OracleFace {
  const { name, mana_cost, type_line, oracle_text, power, toughness, loyalty, defense, colors } = j;
  return { name, mana_cost, type_line, oracle_text, power, toughness, loyalty, defense, colors };
}

/** otherFaces is what else is printed on the card than the face named: its back, its adventure, its other half. */
export function otherFaces(card: OracleCard | null, name: string): OracleFace[] {
  const faces = card?.faces ?? [];
  // A name that is no face's is the whole card's: the front is what `card` describes.
  const shown = faces.some((f) => f.name === name) ? name : faces[0]?.name;
  return faces.filter((f) => f.name !== shown);
}

export interface OracleSource {
  fetch: typeof fetch;
  now: () => number;
  setTimeout: (fn: () => void, ms: number) => void;
  storage: Storage | null;
}

const SPACING = 100;
const OFFLINE_FOR = 60_000;
// REQUEST_TIMEOUT bounds one /cards/named fetch, for the same reason as
// images.ts's REQUEST_TIMEOUT (see there for the measured failure): gorged's
// card-facts proxy shares the art cache's pacing semaphore, whose 429
// backoff sleeps hold it, so a hover lookup can block for minutes — measured
// wedging every subsequent state fetch of a seated client for a whole smoke
// test. Aborting after 10s frees the browser connection; the catch path
// below takes its existing 60s offline rest (nothing is stored, so the name
// re-resolves later) while the server's prewarm warms the cache meanwhile.
const REQUEST_TIMEOUT = 10_000;
// A 503 is the server still fetching this card: asked again by itself, as
// images.ts does, since a card in a choice box has no other source for its
// power, toughness and words.
const PENDING_RETRY_MS = 1_000;
const PENDING_RETRIES = 12;
class TextPending extends Error {}
// An older record the server is renewing is good for this long.
const STALE_FOR = 15_000;
const KEY = 'gorge.oracle.';
// Stored entries of an older shape (without faces) are asked for again.
const VERSION = 2;

// Read once at module load, like basepath. A meta tag is the source of
// choice because it is inert — nothing else on the page reads it. null is
// "the page ships no catalog" (no tag); a string — INCLUDING the empty
// string, from a tag with empty content — is the request prefix, so ""
// means same-origin.
let base: string | null = detect();

function normalize(raw: string): string {
  return raw.replace(/\/+$/, '');
}

function detect(): string | null {
  // vitest runs without a served page (so without a DOM); there is no meta
  // tag to read and no catalog — which is also the correct default.
  if (typeof document === 'undefined') return null;
  const el = document.querySelector('meta[name="gorge-cards"]');
  // PRESENCE is the opt-in bit, even for content="": an empty content
  // normalises to "" and must still be a catalog (the same-origin one),
  // never silently collapse into the no-catalog guard below.
  if (!el) return null;
  return normalize(el?.getAttribute('content') ?? '');
}

/** setOracleBaseForTests is the test hook (the vitest page has no served meta tag); production code never calls it.
 *  null is "no catalog at all" (identical to no meta tag); "" is a SAME-ORIGIN catalog — the exact values detect() can produce. */
export function setOracleBaseForTests(b: string | null): void {
  base = b === null ? null : normalize(b);
}

/**
 * createOracle resolves exact card names to catalog entries with the same
 * discipline as images.ts: memory + localStorage caches, a 100ms request
 * spacing queue, and a 60s offline backoff on any failure other than a 404
 * (a 404 is a KNOWN miss — cached as null, not an error).
 */
export function createOracle(src: Partial<OracleSource> = {}) {
  const env: OracleSource = {
    fetch: src.fetch ?? ((...a) => fetch(...a)),
    now: src.now ?? (() => Date.now()),
    setTimeout: src.setTimeout ?? ((fn, ms) => void setTimeout(fn, ms)),
    storage: src.storage === undefined ? safeStorage() : src.storage,
  };
  const memo = new Map<string, OracleCard | null>();
  const stale = new Set<string>();
  // Names whose older record is due to be asked for again; it stands until the new one is in.
  const due = new Set<string>();
  const pending = new Map<string, Promise<OracleCard | null>>();
  const queue: (() => void)[] = [];
  let offlineUntil = 0;

  const offline = () => env.now() < offlineUntil;

  function fromStorage(name: string): OracleCard | null | undefined {
    try {
      const v = env.storage?.getItem(KEY + name);
      if (v === null || v === undefined) return undefined;
      if (v === '') return null;
      const { v: version, ...card } = JSON.parse(v) as OracleCard & { v?: number };
      return version === VERSION ? card : undefined;
    } catch {
      return undefined;
    }
  }
  function toStorage(name: string, card: OracleCard | null) {
    try {
      env.storage?.setItem(KEY + name, card ? JSON.stringify({ v: VERSION, ...card }) : '');
    } catch {
      /* quota, private mode, or a storage that throws — the cache is best-effort */
    }
  }

  // One lookup every SPACING ms at most; a call that finds nothing else in
  // flight and nothing queued fires straight away, so ordinary sequential
  // use gets no artificial delay.
  function drain() {
    const next = queue.shift();
    if (next) next();
    if (queue.length) env.setTimeout(drain, SPACING);
  }

  async function lookup(name: string): Promise<OracleCard | null> {
    // REQUEST_TIMEOUT (see the constant's comment) bounds the whole lookup —
    // body read included — because every millisecond of it holds a browser
    // connection. The abort is armed through env.setTimeout so the fake-clock
    // tests drive it; aborting an already-settled controller is a no-op.
    const abort = new AbortController();
    let settled = false;
    env.setTimeout(() => { if (!settled) abort.abort(); }, REQUEST_TIMEOUT);
    try {
      const res = await env.fetch(`${base}/cards/named?exact=${encodeURIComponent(name)}`, { headers: { Accept: 'application/json' }, signal: abort.signal });
      if (res.status === 404) return null;
      if (res.status === 503) throw new TextPending(name);
      if (!res.ok) throw new Error(`oracle ${res.status}`);
      const j = (await res.json()) as OracleCard;
      const card: OracleCard = { ...face(j), name: j.name ?? name };
      if (j.faces) card.faces = j.faces.map(face);
      // The server could only give an older record: good for now, not to keep.
      if (res.headers?.get('X-Gorge-Stale')) stale.add(name);
      return card;
    } finally {
      settled = true;
    }
  }

  function text(name: string): Promise<OracleCard | null> {
    // No catalog (no meta tag at all): the honest answer is "we have no
    // text", and the invariant is that not a single request is issued for
    // it. A tag WITH empty content is a catalog (same-origin) and falls
    // through to a real request.
    // A card without a name (face down) has no text either.
    if (base === null || name === '') return Promise.resolve(null);
    const known = () => memo.get(name) ?? null;
    if (memo.has(name) && !due.has(name)) return Promise.resolve(known());
    const stored = fromStorage(name);
    if (stored !== undefined) {
      memo.set(name, stored);
      return Promise.resolve(stored);
    }
    if (offline()) return Promise.resolve(known());
    const inflight = pending.get(name);
    if (inflight) return inflight;

    const idle = queue.length === 0 && pending.size === 0;
    const p = new Promise<OracleCard | null>((resolve) => {
      let tries = 0;
      const run = () => {
        // A queued lookup can sit a while before its turn; re-check offline
        // here too, so a source that went offline after this was queued
        // doesn't still fire once its slot comes up.
        if (offline()) {
          resolve(known());
          return;
        }
        lookup(name)
          .then((c) => {
            memo.set(name, c);
            due.delete(name);
            if (stale.delete(name)) env.setTimeout(() => due.add(name), STALE_FOR);
            else toStorage(name, c);
            resolve(c);
          })
          .catch((e) => {
            if (e instanceof TextPending) {
              if (++tries <= PENDING_RETRIES) env.setTimeout(run, PENDING_RETRY_MS);
              else resolve(known());
              return;
            }
            offlineUntil = env.now() + OFFLINE_FOR;
            resolve(known());
          });
      };
      if (idle) run();
      else {
        queue.push(run);
        if (queue.length === 1) env.setTimeout(drain, SPACING);
      }
    }).finally(() => pending.delete(name));
    pending.set(name, p);
    return p;
  }

  return { text, offline };
}

export const oracle = createOracle();
