import { afterEach, describe, expect, it, vi } from 'vitest';
import { setBasePathForTests, withoutBase } from './basepath';
import { goJoin, parseRoute } from './router';
import { getSeat, initSeatContext } from './seat';

// The page of one version is loaded afresh when a player joins a game; the other version's server lives in the page.
function page(inPage: boolean) {
  const location = { origin: 'https://x.test', href: '' };
  const pushed: string[] = [];
  vi.stubGlobal('window', { location });
  vi.stubGlobal('location', location);
  vi.stubGlobal('document', { querySelector: (q: string) => (inPage && q === 'meta[name="gorge-in-page"]' ? {} : null) });
  vi.stubGlobal('history', { pushState: (_: unknown, __: string, url: string) => pushed.push(url) });
  vi.stubGlobal('dispatchEvent', () => true);
  vi.stubGlobal('PopStateEvent', class {});
  return { location, pushed };
}

afterEach(() => {
  vi.unstubAllGlobals();
  setBasePathForTests('');
  initSeatContext('');
});

describe('joining a game', () => {
  it('loads the page again when the server is elsewhere', () => {
    const { location, pushed } = page(false);
    goJoin('/t/g1?seat=0&token=abc');
    expect(location.href).toBe('/t/g1?seat=0&token=abc');
    expect(pushed).toEqual([]);
  });
  it('stays in the page when the server lives in it, with the new seat', () => {
    const { location, pushed } = page(true);
    setBasePathForTests('/battlesphere/');
    for (const join of ['/t/g1?seat=0&token=abc', '/battlesphere/t/g1?seat=0&token=abc']) {
      goJoin(join);
      expect(pushed.pop()).toBe('/battlesphere/t/g1?seat=0&token=abc');
      expect(getSeat()?.seat).toBe(0);
    }
    expect(location.href).toBe('');
  });
});

describe('withoutBase', () => {
  it('leaves other paths alone', () => {
    expect(withoutBase('/t/g1')).toBe('/t/g1');
    setBasePathForTests('/battlesphere');
    expect(withoutBase('/battlesphere')).toBe('/');
    expect(withoutBase('/battlesphere/')).toBe('/');
    expect(withoutBase('/battlespheres/t/g1')).toBe('/battlespheres/t/g1');
    expect(parseRoute('/battlesphere/t/g1')).toEqual({ kind: 'table', table: 'g1' });
  });
});
