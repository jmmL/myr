import type { Browser, Page } from 'playwright';
import { beforeAll, describe, expect, it } from 'vitest';
import { browserURL, sharedBrowser } from '../test/browser';

let browser: Browser;
beforeAll(async () => {
  browser = await sharedBrowser();
});

const SPINNER = 'Lifelink (Damage dealt by this creature also causes you to gain that much life.)\nWhenever this creature attacks, you may draw cards equal to its power. If you do, discard that many cards.\n{1}, Pay 2 life: A long last ability, so that the words need more room than a printed card would leave them.';
const KNOT = { name: 'Ondu Knotmaster', mana_cost: '{2}{W}{B}', type_line: 'Creature — Kor Rogue', oracle_text: 'Lifelink\nWhenever another modified creature you control dies, put two +1/+1 counters on this creature.', power: '2', toughness: '2' };
const LINE = { name: 'Throw a Line', mana_cost: '{W}{B}', type_line: 'Sorcery — Adventure', oracle_text: 'Distribute two +1/+1 counters among one or two target creatures. (Then exile this card. You may cast the creature later from exile.)' };
const STUDENT = { name: 'Tamiyo, Inquisitive Student', mana_cost: '{U}', type_line: 'Legendary Creature — Moonfolk Wizard', oracle_text: 'Flying\nWhenever Tamiyo attacks, investigate.\nWhen you draw your third card in a turn, exile Tamiyo, then return her to the battlefield transformed.', power: '0', toughness: '3' };
const SCHOLAR = { name: 'Tamiyo, Seasoned Scholar', type_line: 'Legendary Planeswalker — Tamiyo', oracle_text: '+2: Until your next turn, whenever a creature attacks you or a planeswalker you control, it gets -1/-0 until end of turn.\n−3: Return target instant or sorcery card from your graveyard to your hand. If it is a green card, add one mana of any color.\n−7: Draw cards equal to half the number of cards in your library, rounded up. You get an emblem with "You have no maximum hand size."', loyalty: '2', colors: ['G', 'U'] };
const ODD = [[KNOT, LINE], [STUDENT, SCHOLAR]];
const svg = (fill: string) => `<svg xmlns="http://www.w3.org/2000/svg" width="626" height="457"><rect width="626" height="457" fill="${fill}"/></svg>`;

/** The set-up board (BoardLinks.fixture) with a server that offers the artwork and the printed card of everything. */
async function open(query: string, width: number, height: number): Promise<{ page: Page; pictures: string[] }> {
  const page = await browser.newPage({ viewport: { width, height }, hasTouch: Math.min(width, height) < 600 });
  const pictures: string[] = [];
  await page.route('**/art/named**', (r) => r.fulfill({ json: { image_uris: { normal: '/art/blob/printed.svg', art_crop: '/art/blob/artwork.svg' } } }));
  await page.route('**/art/blob/**', (r) => {
    pictures.push(new URL(r.request().url()).pathname);
    return r.fulfill({ contentType: 'image/svg+xml', body: svg('teal') });
  });
  await page.route('**/cards/named**', (r) => {
    const name = new URL(r.request().url()).searchParams.get('exact');
    if (name === 'Horrid Shadowspinner') return r.fulfill({ json: { name, mana_cost: '{1}{U}{B}', type_line: 'Creature — Horror', oracle_text: SPINNER, power: '2', toughness: '3' } });
    if (name === 'Island') return r.fulfill({ json: { name, type_line: 'Basic Land — Island', oracle_text: '({T}: Add {U}.)' } });
    for (const faces of ODD) for (const f of faces) if (f.name === name) return r.fulfill({ json: { ...f, v: 2, faces } });
    return r.fulfill({ status: 404, json: {} });
  });
  await page.goto(`${browserURL}src/components/BoardLinks.fixture.html?${query}`);
  return { page, pictures };
}

/** What a face says, and whether all of it can be read. */
async function face(page: Page, name: string, within: string) {
  const at = page.locator(`${within} .card-image`, { has: page.locator('.vec__name', { hasText: name }) }).first();
  await at.locator('.vec__type', { hasText: /\w/ }).waitFor();
  await at.locator('.vec__rules > *').first().waitFor();
  return at.evaluate((el) => {
    const rules = el.querySelector<HTMLElement>('.vec__rules')!;
    const box = el.getBoundingClientRect();
    const last = rules.lastElementChild!.getBoundingClientRect();
    return {
      pt: el.querySelector('.vec__pt')?.textContent ?? null,
      words: rules.textContent!.replace(/\s+/g, ' '),
      size: parseFloat(getComputedStyle(rules).fontSize),
      cut: rules.scrollHeight > rules.clientHeight + 1 || last.bottom > box.bottom,
    };
  });
}

describe('cards in a choice box', () => {
  for (const [w, h] of [[1280, 800], [390, 780], [780, 390]] as const) {
    it(`scry shows power, toughness and every printed word, in our own frame, at ${w}x${h}`, async () => {
      const { page, pictures } = await open('scry', w, h);
      const spinner = await face(page, 'Horrid Shadowspinner', '[data-arrange]');
      expect(spinner.pt).toBe('2/3');
      expect(spinner.words).toContain('Damage dealt by this creature also causes you to gain that much life.');
      expect(spinner.words).toContain('than a printed card would leave them.');
      expect(spinner.size).toBeGreaterThanOrEqual(9.5);
      expect(spinner.cut).toBe(false);
      expect((await face(page, 'Island', '[data-arrange]')).pt).toBeNull();
      // the numbers are in sight before anything is scrolled, clear of the pinned buttons
      expect(await page.locator('[data-arrange] .vec__pt').first().evaluate((el) => {
        const b = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2)) || b.bottom <= document.querySelector('[data-prompt-footer]')!.getBoundingClientRect().top;
      })).toBe(true);

      await page.locator('[data-arrange-open]').click();
      const big = await face(page, 'Horrid Shadowspinner', '[data-arrange-body]');
      expect(big.pt).toBe('2/3');
      expect(big.cut).toBe(false);

      expect(pictures).toContain('/art/blob/artwork.svg');
      expect(pictures).not.toContain('/art/blob/printed.svg');
      await page.close();
    });
  }

  for (const [query, kind] of [['look', 'cards looked at'], ['grave', 'targets in a graveyard']] as const) {
    for (const [w, h] of [[1280, 800], [390, 780]] as const) {
      it(`${kind} are shown whole, and a click chooses one, at ${w}x${h}`, async () => {
        const { page } = await open(query, w, h);
        const spinner = await face(page, 'Horrid Shadowspinner', '[data-cards-prompt]');
        expect(spinner.pt).toBe('2/3');
        expect(spinner.words).toContain('than a printed card would leave them.');
        expect(spinner.cut).toBe(false);
        await page.locator('[data-cards-prompt] [data-option="1"]').click();
        if (query === 'look') await page.locator('[data-cards-prompt] [data-submit]').click();
        const posted = () => page.evaluate(() => (window as unknown as { __posted: string[] }).__posted);
        if (query === 'grave' && (await posted()).length === 0) await page.locator('[data-cards-prompt] [data-option="1"]').click();
        await expect.poll(posted).toHaveLength(1);
        expect((await posted())[0]).toMatch(/\[1\]/);
        await page.close();
      });
    }
  }

  it('says whose graveyard a card is in when it could be either', async () => {
    const { page } = await open('grave&both', 1280, 800);
    await page.locator('[data-whose]').first().waitFor();
    expect(await page.locator('[data-whose]').allTextContents()).toEqual(['Yours', 'Yours', 'Bot']);
    await page.close();
  });

  it('asks again for words the server is still fetching', async () => {
    const { page } = await open('look', 1280, 800);
    let refused = 0;
    await page.route('**/cards/named**', (r) => (refused++ < 2 ? r.fulfill({ status: 503, body: 'pending' }) : r.fallback()));
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    expect((await face(page, 'Horrid Shadowspinner', '[data-cards-prompt]')).pt).toBe('2/3');
    expect(refused).toBeGreaterThan(2);
    await page.close();
  });

  it('shows them without a picture too', async () => {
    const { page } = await open('scry', 1280, 800);
    await page.unroute('**/art/named**');
    await page.route('**/art/named**', (r) => r.fulfill({ status: 404, json: {} }));
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    const spinner = await face(page, 'Horrid Shadowspinner', '[data-arrange]');
    expect(spinner.pt).toBe('2/3');
    expect(spinner.words).toContain('than a printed card would leave them.');
    await page.close();
  });
});

describe('the number in the corner', () => {
  it('is there for a Vehicle and a battle too', async () => {
    const { page } = await open('look', 1280, 800);
    await page.route('**/cards/named**', (r) => {
      const name = new URL(r.request().url()).searchParams.get('exact')!;
      return r.fulfill({ json: name === 'Horrid Shadowspinner' ? { name, type_line: 'Battle — Siege', oracle_text: 'A.', defense: '5' } : { name, type_line: 'Artifact — Vehicle', oracle_text: 'Crew 1', power: '3', toughness: '4' } });
    });
    await page.evaluate(() => localStorage.clear());
    await page.reload();
    const corners = page.locator('[data-cards-prompt] .vec__art :is(.vec__pt, .vec__loyalty)');
    await expect.poll(async () => [...new Set(await corners.allTextContents())].sort()).toEqual(['3/4', '5']);
    await page.close();
  });
});

describe('a card with several parts', () => {
  /** What of `el`'s own box lies outside `box` or is scrolled away inside it. */
  const inside = (page: Page, el: string, box: string) => page.locator(el).first().evaluate((e, b) => {
    const [r, o] = [e.getBoundingClientRect(), e.closest(b)!.getBoundingClientRect()];
    return r.height > 0 && r.top >= o.top - 1 && r.bottom <= o.bottom + 1 && r.left >= o.left - 1 && r.right <= o.right + 1;
  }, box);

  for (const [w, h] of [[1280, 800], [390, 780], [780, 390]] as const) {
    for (const [query, where] of [['odd=0,3', '[data-cards-prompt]'], ['odd=bottom', '[data-opening-hand]']] as const) {
      it(`shows every part whole and the numbers in the picture's corner, ${query} at ${w}x${h}`, async () => {
        const { page } = await open(query, w, h);
        const knot = await face(page, 'Ondu Knotmaster', where);
        expect(knot.pt).toBe('2/2');
        expect(knot.words).toContain('Whenever another modified creature you control dies');
        expect(knot.cut).toBe(false);
        const at = `${where} [data-card-part="Throw a Line"]`;
        await page.locator(at).waitFor();
        const text = (await page.locator(at).textContent())!.replace(/\s+/g, ' ');
        expect(text).toContain('Sorcery — Adventure');
        expect(text).toContain('You may cast the creature later from exile.)');
        expect(await inside(page, `${at} .rules p:last-child`, '.card-image')).toBe(true);
        const scholar = `${where} [data-card-part="Tamiyo, Seasoned Scholar"]`;
        expect(await page.locator(`${scholar} .corner`).textContent()).toBe('2');
        expect(await inside(page, `${scholar} .rules p:last-child`, '.card-image')).toBe(true);
        // the corner of the picture, as on the board
        const [pt, art] = await page.locator(`${where} .vec__art`, { has: page.locator('.vec__pt') }).first().evaluate((e) => [e.querySelector('.vec__pt')!, e].map((x) => { const b = x.getBoundingClientRect(); return { right: b.right, bottom: b.bottom, size: parseFloat(getComputedStyle(x).fontSize) }; }));
        expect(art.right - pt.right).toBeLessThan(4);
        expect(art.bottom - pt.bottom).toBeLessThan(4);
        expect(pt.size).toBeGreaterThanOrEqual(15);
        await page.close();
      });
    }

    it(`names the other part on a card in hand, at ${w}x${h}`, async () => {
      const { page } = await open('odd=hand', w, h);
      const line = page.locator('[data-card-part="Throw a Line"]').first();
      await line.waitFor();
      expect(await line.locator('.rules').count()).toBe(0);
      expect(await line.evaluate((e) => (e as HTMLElement).offsetHeight)).toBeLessThan(26);
      await page.close();
    });
  }

  for (const [query, w, h, on] of [['odd=play', 1280, 800, 'Tamiyo, Seasoned Scholar'], ['odd=play', 780, 390, 'Tamiyo, Seasoned Scholar'], ['odd=play', 390, 780, 'Tamiyo, Seasoned Scholar'], ['odd=play&live', 1280, 800, 'Tamiyo, Seasoned Scholar'], ['odd=play&live', 780, 390, 'Tamiyo, Seasoned Scholar'], ['odd=play&live', 390, 780, 'Tamiyo, Seasoned Scholar'], ['odd=play&live', 667, 375, 'Tamiyo, Seasoned Scholar'], ['odd=0,3', 1280, 800, 'Tamiyo, Inquisitive Student'], ['odd=0,3', 780, 390, 'Tamiyo, Inquisitive Student']] as const) {
    it(`the details show both parts on the screen, ${query} at ${w}x${h}`, async () => {
      const { page } = await open(query, w, h);
      const name = page.locator(query.startsWith('odd=play') ? '[data-obj]' : '[data-cards-prompt] [data-option]', { hasText: on }).first();
      await name.scrollIntoViewIfNeeded();
      await name.hover();
      const other = on === SCHOLAR.name ? STUDENT : SCHOLAR;
      const part = page.locator(`.card-detail [data-card-part="${other.name}"]`);
      await part.waitFor();
      await expect.poll(async () => inside(page, `.card-detail [data-card-part="${other.name}"] .rules p:last-child`, '.card-detail')).toBe(true);
      const box = (await page.locator('.card-detail').boundingBox())!;
      expect(box.y).toBeGreaterThanOrEqual(0);
      expect(box.y + box.height).toBeLessThanOrEqual(h);
      expect(box.x + box.width).toBeLessThanOrEqual(w);
      await page.close();
    });
  }
});

it('the zoomed card shows every part, and scrolls when it is taller than the screen', async () => {
  for (const [w, h] of [[1280, 800], [390, 780], [780, 390]] as const) {
    const { page } = await open('odd=zoom', w, h);
    const last = page.locator('[data-zoom-card] [data-card-part] .rules p:last-child');
    await last.scrollIntoViewIfNeeded();
    const [box, zoom] = [(await last.boundingBox())!, (await page.locator('[data-zoom-card]').boundingBox())!];
    expect(zoom.y).toBeGreaterThanOrEqual(0);
    expect(zoom.x).toBeGreaterThanOrEqual(0);
    expect(zoom.y + zoom.height).toBeLessThanOrEqual(h);
    expect(box.y + box.height).toBeLessThanOrEqual(zoom.y + zoom.height + 1);
    await page.close();
  }
});

describe('choosing a target', () => {
  const YELLOW = 'rgb(244, 222, 74)';
  for (const [w, h] of [[1280, 800], [390, 780]] as const) {
    it(`marks a creature, a player and a spell on the stack in the attack's yellow, at ${w}x${h}`, async () => {
      const { page } = await open('counter', w, h);
      const style = (selector: string, property: 'boxShadow' | 'outlineColor' | 'backgroundColor') => page.locator(selector).first().evaluate((el, p) => getComputedStyle(el)[p], property);
      await page.locator('[data-floating-stack]').waitFor();
      expect(await style('.card-tile[data-tone="initiative"]', 'boxShadow')).toContain(YELLOW);
      expect(await style('[data-action-icon="target"]', 'backgroundColor')).toBe(YELLOW);
      expect(await style('[data-seat-box="1"]', 'boxShadow')).toContain(YELLOW);
      if (w < 600) {
        expect(await style('[data-floating-stack]', 'outlineColor')).toBe(YELLOW);
        await page.locator('[data-floating-stack]').click();
      }
      expect(await style('[data-stack-item]', 'outlineColor')).toBe(YELLOW);
      // what is on stays teal
      expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--turn-yours').trim())).toBe('#57cbbd');

      const posted = () => page.evaluate(() => (window as unknown as { __posted: string[] }).__posted);
      if (w < 600) {
        // the picture reads the card instead
        await page.locator('[data-stack-item] .art').first().tap();
        await page.locator('.card-detail').waitFor();
        expect(await posted()).toHaveLength(0);
      }
      await page.locator('[data-stack-item] .name').first().click();
      await expect.poll(posted).toHaveLength(1);
      expect((await posted())[0]).toMatch(/\[1\]/);
      await page.close();
    });
  }

  it('an ability on the stack is no target because its source is one', async () => {
    const { page } = await open('counter&trigger', 1280, 800);
    const tile = (name: string) => page.locator('[data-stack-item]', { hasText: name });
    await tile('Eldrazi Repurposer').waitFor();
    expect(await tile('Eldrazi Repurposer').getAttribute('class')).toMatch(/\btarget\b/);
    expect(await tile('Annoyed Altisaur').getAttribute('class')).not.toMatch(/\btarget\b/);
    await tile('Annoyed Altisaur').click();
    expect(await page.evaluate(() => (window as unknown as { __posted: string[] }).__posted)).toHaveLength(0);
    await page.close();
  });

  it('ordering your triggers offers no spell on the stack', async () => {
    const { page } = await open('counter&order', 1280, 800);
    const spell = page.locator('[data-stack-item]', { hasText: 'Eldrazi Repurposer' });
    await spell.waitFor();
    expect(await spell.getAttribute('class')).not.toMatch(/\btarget\b/);
    await page.close();
  });

  it('leaves everything else you may use teal', async () => {
    const { page } = await open('act', 1280, 800);
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--accent').trim())).toBe('#57cbbd');
    await page.close();
  });
});

it('a token shows its own rules, with its picture and without', async () => {
  for (const drawn of [true, false]) {
    const { page } = await open('token', 1280, 800);
    if (drawn) await page.route('**/art/token**', (r) => r.fulfill({ json: { image_uris: { art_crop: '/art/blob/artwork.svg' } } }));
    else await page.route('**/art/token**', (r) => r.fulfill({ status: 404, json: {} }));
    await page.reload();
    await page.locator('.card-tile.token').hover();
    const detail = page.locator('.card-detail');
    await expect.poll(() => detail.textContent()).toContain('When this token dies, create a 6/6 blue Whale creature token');
    expect(await detail.textContent()).toContain('3/3');
    await page.close();
  }
});

it('the power getting through, lethal or not, stands at your life total and not in a sentence', async () => {
  for (const [w, h] of [[1280, 800], [390, 780], [780, 390]] as const) {
    const { page } = await open('fight=2', w, h);
    const mark = page.locator('[data-attack-mark]');
    await mark.waitFor();
    expect((await mark.textContent())!.trim()).toBe('9');
    expect(await page.locator('body').textContent()).not.toContain("You'd take");
    await page.close();
  }
});
