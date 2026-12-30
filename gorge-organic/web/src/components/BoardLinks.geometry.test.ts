import type { Browser } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

let browser: Browser;
beforeAll(async () => {
  browser = await sharedBrowser();
});

/** The set-up board (BoardLinks.fixture), measured by card name. */
async function measure(width: number, height: number) {
  const page = await browser.newPage({ viewport: { width, height } });
  await page.goto(`${browserURL}src/components/BoardLinks.fixture.html`);
  await page.waitForSelector('[data-tucked]');
  const out = await page.evaluate(() => {
    const box = (el: Element) => {
      const r = el.getBoundingClientRect();
      return { left: r.left, right: r.right, top: r.top, bottom: r.bottom };
    };
    const tucked = [...document.querySelectorAll('[data-tucked]')].map((el) => {
      const strip = el.querySelector('.strip')!;
      const s = box(strip);
      const host = el.closest('.tile-wrap')!.querySelector(':scope > .card-tile')!;
      // the name can be pointed at: nothing lies over the strip's left part
      const hit = document.elementFromPoint(s.left + 8, (s.top + s.bottom) / 2);
      return { name: strip.textContent!.trim(), how: el.getAttribute('data-tucked'), host: host.querySelector('.art-name')!.textContent, seat: el.closest('[data-seat]')!.getAttribute('data-seat'), strip: s, hostBox: box(host), panel: box(el.closest('[data-seat]')!), reachable: strip.contains(hit) };
    });
    const counters = [...document.querySelectorAll('[data-player-counter]')].map((el) => ({ label: el.getAttribute('aria-label'), box: box(el) }));
    return { tucked, counters };
  });
  await page.close();
  return out;
}

describe('cards under a permanent', () => {
  for (const [w, h] of [[1280, 800], [390, 780]] as const) {
    it(`lie with their host on either side of the table, names reachable, at ${w}x${h}`, async () => {
      const { tucked, counters } = await measure(w, h);
      const links = tucked.map((t) => `${t.seat}: ${t.name} ${t.how} ${t.host}`).sort();
      expect(links).toEqual([
        '0: Cranial Ram attached Riddle Gate Gargoyle',
        '0: Dog Umbra attached Riddle Gate Gargoyle',
        '0: Writhing Chrysalis exiled Static Prison',
        '1: Dreamtide Whale exiled Banishing Light',
        "1: Inventor's Axe attached Annoyed Altisaur",
        '1: Utter Insignificance attached Annoyed Altisaur',
      ]);
      for (const t of tucked) {
        expect(t.reachable, t.name).toBe(true);
        expect(t.strip.top, t.name).toBeGreaterThanOrEqual(t.panel.top);
        if (t.how === 'attached') expect(t.strip.bottom, t.name).toBeLessThanOrEqual(t.hostBox.top + 1);
        else expect(t.strip.left, t.name).toBeLessThan(t.hostBox.left - 8);
      }
      expect(counters.map((c) => c.label).sort()).toEqual(['2 energy counters', '3 poison counters', '5 energy counters']);
      for (const c of counters) {
        expect(c.box.left).toBeGreaterThanOrEqual(0);
        expect(c.box.right).toBeLessThanOrEqual(w);
      }
    });
  }

  it("keep a host's own action button on the host, clear of its Aura's", async () => {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?act`);
    const button = page.getByRole('button', { name: /activations for Riddle Gate Gargoyle/ });
    await button.waitFor();
    const host = await page.locator('.card-tile', { hasText: 'Riddle Gate Gargoyle' }).first().boundingBox();
    const box = (await button.boundingBox())!;
    expect(box.y).toBeGreaterThanOrEqual(host!.y - 1);
    const hit = await page.evaluate(([x, y]) => document.elementFromPoint(x, y)?.closest('button')?.getAttribute('aria-label'), [box.x + box.width / 2, box.y + box.height / 2]);
    expect(hit).toContain('Riddle Gate Gargoyle');
    await page.close();
  });

  it('ask what an optional trigger costs, beside what it does', async () => {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?ask`);
    const dock = page.locator('[data-prompt-title]');
    await dock.waitFor();
    expect(await dock.textContent()).toBe('Pay 2 energy?');
    expect(await page.locator('[data-prompt-plain]').textContent()).toContain('When you do, target creature you control gains lifelink');
    expect(await page.getByText("Don't pay").count()).toBe(1);
    await page.close();
  });

  it('declared blocks: the letters stay on the creatures, and a blocker leaves the pile', async () => {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?blocks`);
    await page.waitForSelector('[data-combat-role]');
    const worn = await page.evaluate(() => [...document.querySelectorAll('[data-combat-role]')].map((el) => `${el.querySelector('.art-name')!.textContent} ${el.querySelector('.combat-tag')!.textContent!.trim()}`).sort());
    expect(worn).toEqual(['Annoyed Altisaur A', 'Eldrazi Repurposer B', 'Glyph Elemental ⛨B', 'Riddle Gate Gargoyle ⛨A']);
    expect(await page.locator('.card-tile', { hasText: 'Glyph Elemental' }).count()).toBe(2);
    expect(await page.locator('[data-tucked]').count()).toBe(6);
    await page.close();
  });
});

describe('a crowded board', () => {
  for (const [w, h] of [[1440, 860], [402, 778], [844, 390]] as const) {
    it(`draws every nonland card one size, whole and unstacked, and says what is out of sight, at ${w}x${h}`, async () => {
      const read = async (crowd: string) => {
        const page = await browser.newPage({ viewport: { width: w, height: h } });
        await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?crowd=${crowd}`);
        await page.waitForSelector('.card-tile');
        if (crowd === 'big') await page.waitForSelector('.more:not([hidden])');
        await page.waitForTimeout(500); // the board measures itself after its first draw
        const out = await page.evaluate(() => {
          const rows = [...document.querySelectorAll('.region')].map((r) => ({ key: r.getAttribute('data-zone-row')!, items: [...r.querySelectorAll(':scope > .item')].map((i) => i.getBoundingClientRect()) }));
          const whole = Math.max(...[...document.querySelectorAll('.region:not([data-zone-row="lands"]) .card-tile:not(.tapped) .slot')].map((s) => (s as HTMLElement).offsetWidth));
          return {
            narrow: [...document.querySelectorAll('.region[data-zone-row="others"]')].filter((r) => r.querySelector('.item') && r.clientWidth < whole).length,
            widths: [...new Set([...document.querySelectorAll('.region:not([data-zone-row="lands"]) .card-tile:not(.tapped) .slot')].map((s) => (s as HTMLElement).offsetWidth))],
            covered: rows.flatMap((r) => r.items.slice(1).filter((b, i) => b.left < r.items[i].right - 1).map(() => r.key)),
            animated: [...document.querySelectorAll('.card-tile')].find((t) => t.textContent!.includes('Restless Fortress'))?.closest('.region')!.getAttribute('data-zone-row'),
          };
        });
        await page.close();
        return out;
      };
      const [small, big] = [await read('small'), await read('big')];
      expect([small.narrow, big.narrow]).toEqual([0, 0]);
      expect(small.widths).toHaveLength(1);
      expect(big.widths).toEqual(small.widths);
      expect(big.covered).toEqual([]);
      expect(big.animated).toBe('creatures');
    });
  }
});

describe('the lands', () => {
  const counts = () => [...document.querySelectorAll('.region[data-zone-row="lands"] .item')].map((i) => i.querySelector('[data-obj-group]')?.getAttribute('data-obj-group') ?? i.querySelector('[data-obj]')!.getAttribute('data-obj'));

  for (const [w, h, query] of [[1100, 620, 'lands=some'], [1000, 700, 'lands=some'], [1280, 650, 'lands=many'], [1440, 700, 'lands=many']] as const) {
    it(`stack the same whatever size the window had before, at ${w}x${h}`, async () => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?${query}`);
      await page.waitForSelector('.card-tile');
      await page.waitForTimeout(400);
      const first = await page.evaluate(counts);
      for (const [dw, dh] of [[-300, 0], [0, 300], [200, 0]]) {
        await page.setViewportSize({ width: w + dw, height: h + dh });
        await page.waitForTimeout(150);
        await page.setViewportSize({ width: w, height: h });
        await page.waitForTimeout(150);
        expect(await page.evaluate(counts), `${dw},${dh}`).toEqual(first);
      }
      await page.close();
    });
  }

  for (const [w, h] of [[1440, 860], [402, 778], [844, 390]] as const) {
    const open = async (query: string) => {
      const page = await browser.newPage({ viewport: { width: w, height: h } });
      await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?${query}`);
      await page.waitForSelector('.card-tile');
      await page.waitForTimeout(400); // the board measures itself after its first draw
      return page;
    };
    type Item = { seat: string; id: string; name: string; left: number; right: number; count: number; tapped: boolean };
    const read = () => {
      const rows = [...document.querySelectorAll<HTMLElement>('.region[data-zone-row="lands"]')];
      const items: Item[] = rows.flatMap((r) => [...r.querySelectorAll(':scope > .item')].map((i) => {
        const b = i.getBoundingClientRect();
        const tile = i.querySelector('.card-tile')!;
        return { seat: r.closest('[data-seat]')!.getAttribute('data-seat')!, id: tile.getAttribute('data-obj')!, name: tile.querySelector('.art-name')!.textContent!.trim(), left: b.left, right: b.right, count: i.querySelector('[data-obj-group]')?.getAttribute('data-obj-group')!.split(',').length ?? 1, tapped: tile.classList.contains('tapped') };
      }));
      return { items, over: rows.filter((r) => r.hasAttribute('data-over')).length };
    };

    it(`lie spread out in clusters while there is room, at ${w}x${h}`, async () => {
      const page = await open('lands=few');
      const { items, over } = await page.evaluate(read);
      expect(over).toBe(0);
      expect(items.filter((i) => i.seat === '0').map((i) => i.name)).toEqual(['Island', 'Island', 'Forest', 'Forest', 'Evolving Wilds']);
      expect(items.filter((i) => i.seat === '1').map((i) => i.name)).toEqual(['Swamp', 'Mountain', 'Mountain']);
      expect(items.every((i) => i.count === 1)).toBe(true);
      await page.close();
    });

    it(`are drawn once each beside the creatures, at ${w}x${h}`, async () => {
      const page = await open('lands=few&beside');
      const { items } = await page.evaluate(read);
      const held = (seat: string) => items.filter((i) => i.seat === seat).reduce((n, i) => n + i.count, 0);
      expect([held('0'), held('1')]).toEqual([5, 3]);
      expect(new Set(items.map((i) => i.id)).size).toBe(items.length);
      await page.close();
    });

    it(`keep their groups when a spell goes on the stack or one of two alike artifacts is tapped, at ${w}x${h}`, async () => {
      for (const query of ['lands=few&others=2&same', 'lands=some&others=2&same', 'lands=few', 'lands=some', 'lands=many&others=2&same', 'lands=many&others=3&same']) {
        const page = await open(query);
        const groups = async () => (await page.evaluate(read)).items.map((i) => `${i.id} x${i.count}`);
        const before = await groups();
        await page.evaluate(() => (window as unknown as { __stack: (n: number) => void }).__stack(1));
        await page.waitForTimeout(150);
        expect(await groups(), query).toEqual(before);
        const piles = query.includes('others=3') ? 3 : 2;
        const kite = await page.evaluate(() => [...document.querySelectorAll('[data-own-board] [data-zone-row="others"] [data-obj]')][0]?.getAttribute('data-obj'));
        if (kite) {
          await page.evaluate((id) => (window as unknown as { __tap: (id: number) => void }).__tap(id), Number(kite));
          await page.waitForTimeout(150);
          expect(await page.locator('[data-own-board] [data-zone-row="others"] .item').count(), query).toBe(piles);
          expect(await groups(), query).toEqual(before);
        }
        await page.close();
      }
    });

    it(`stay where they are when one is tapped, at ${w}x${h}`, async () => {
      const page = await open('lands=few');
      const before = (await page.evaluate(read)).items;
      const one = before.find((i) => i.seat === '0' && !i.tapped)!;
      await page.evaluate((id) => (window as unknown as { __tap: (id: number) => void }).__tap(id), Number(one.id));
      await page.waitForTimeout(300);
      const after = (await page.evaluate(read)).items;
      expect(after.find((i) => i.id === one.id)!.tapped).toBe(true);
      expect(after.map((i) => [i.id, i.left, i.right])).toEqual(before.map((i) => [i.id, i.left, i.right]));
      await page.close();
    });

    it(`fill the row, then stack one group at a time without the row scrolling, at ${w}x${h}`, async () => {
      const page = await open('lands=few&others=1');
      let piled: string[] = [];
      let spread = 0;
      for (let n = 0; n < 16; n++) {
        await page.evaluate((name) => (window as unknown as { __lands: (name: string) => void }).__lands(name), n % 2 ? 'Forest' : 'Island');
        await page.waitForTimeout(60);
        const { items, over } = await page.evaluate(read);
        const own = items.filter((i) => i.seat === '0');
        const now = own.filter((i) => i.count > 1).map((i) => i.name);
        for (const p of piled) expect(now, `land ${n}`).toContain(p);
        expect(now.length - piled.length, `land ${n}`).toBeLessThanOrEqual(w === 402 ? 2 : 1); // beside an artifact a phone is short of room for both at once
        if (own.some((i) => i.count === 1 && i.name !== 'Evolving Wilds')) {
          spread++;
          expect(over, `land ${n}`).toBe(0);
        }
        expect(own.reduce((s, i) => s + i.count, 0)).toBe(6 + n);
        piled = now;
      }
      expect(piled.length).toBeGreaterThan(0);
      if (w > 402) expect(spread).toBeGreaterThan(0);
      await page.close();
    });
  }
});
