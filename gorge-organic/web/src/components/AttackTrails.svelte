<script lang="ts">
  import type { View } from '../protocol';
  import type { CardOptions } from '../lib/cardoptions';
  import type { End } from '../lib/arrows';
  import { attacks, embers, trail, type Attack, type Box, type Point, type Trail } from '../lib/attacktrails';
  import { motionStore } from '../lib/motion/settings.svelte';
  import { form } from '../lib/formfactor.svelte';

  /**
   * AttackTrails shows who attacks what: embers drift from every attacker to
   * the middle of the board, where those with the same target join into one
   * stream to it, and a mark there gives the power that gets through. The
   * trails lie behind the cards; only the marks are in front.
   */
  let { view, options = null, stage }: { view: View; options?: CardOptions | null; stage: HTMLElement | null } = $props();

  const all = $derived(view.over ? [] : attacks(view, options));
  const moving = $derived(motionStore.effective !== 'off');

  interface Placed extends Trail { attack: Attack; key: string; mark: Point }
  let placed = $state.raw<Placed[]>([]);
  let still = $state<HTMLCanvasElement | null>(null);
  let sparks = $state<HTMLCanvasElement | null>(null);

  function tile(end: End): Element | null {
    if (!stage) return null;
    const shown = (el: Element) => el.getBoundingClientRect().width > 0;
    if ('seat' in end) return [...stage.querySelectorAll(`[data-seat-anchor="${end.seat}"]`)].find(shown) ?? null;
    return [...stage.querySelectorAll(`.card-tile[data-obj="${end.obj}"]`)].find(shown)
      ?? [...stage.querySelectorAll('[data-obj-group]')].find((el) => shown(el) && el.getAttribute('data-obj-group')?.split(',').includes(String(end.obj))) ?? null;
  }

  function place(): Placed[] {
    if (!stage) return [];
    const base = stage.getBoundingClientRect();
    const box = (el: Element): Box => {
      const r = el.getBoundingClientRect();
      let { left, right } = r;
      // A card scrolled out of its row: its trail starts at the end it left by.
      const row = el.closest('.region[data-over]')?.getBoundingClientRect();
      if (row) {
        const half = Math.min(r.width, row.width) / 2;
        const middle = Math.min(Math.max(r.left + r.width / 2, row.left + half), row.right - half);
        [left, right] = [middle - half, middle + half];
      }
      return { left: left - base.left, right: right - base.left, top: r.top - base.top, bottom: r.bottom - base.top };
    };
    const strip = stage.querySelector('[data-centre-strip]');
    const line = strip ? box(strip) : null;
    const midY = line ? (line.top + line.bottom) / 2 : base.height / 2;
    const out: Placed[] = [];
    for (const attack of all) {
      const target = tile(attack.to);
      // Attackers in one pile share its card, and so one trail.
      const tiles: { el: Element; blocked: boolean }[] = [];
      for (const a of attack.attackers) {
        const el = tile({ obj: a.obj });
        const seen = tiles.find((x) => x.el === el);
        if (seen) seen.blocked &&= a.blocked;
        else if (el) tiles.push({ el, blocked: a.blocked });
      }
      if (!target || tiles.length === 0) continue;
      const to = box(target);
      // At a player it is the life total that is attacked, wherever it stands in its box.
      const life = 'seat' in attack.to ? target.querySelector('[data-life]') : null;
      if (life) [to.left, to.right] = [box(life).left, box(life).right];
      const t = trail(tiles.map(({ el, blocked }) => ({ box: box(el), blocked })), to, midY);
      out.push({ ...t, attack, key: JSON.stringify(attack.to), mark: markAt(attack.to, to, t.end) });
    }
    return out;
  }

  /** Where the power stands: at the life total's edge, or on a card's edge clear of its name and its loyalty or defence. */
  function markAt(to: End, b: Box, end: Point): Point {
    if (end[1] === b.bottom) return [Math.max(24, end[0]), b.bottom + 9];
    return 'seat' in to ? [Math.max(24, end[0]), b.top - 4] : [b.left + 15, b.bottom - 5];
  }

  function ribbon(c: CanvasRenderingContext2D, path: Point[], width: (u: number) => number, colour: string, alpha: (u: number) => number): void {
    const n = path.length - 1;
    const left: Point[] = [];
    const right: Point[] = [];
    path.forEach((p, i) => {
      const a = path[Math.max(0, i - 1)];
      const b = path[Math.min(n, i + 1)];
      const long = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
      const half = width(i / n) / 2;
      const [nx, ny] = [(-(b[1] - a[1]) / long) * half, ((b[0] - a[0]) / long) * half];
      left.push([p[0] + nx, p[1] + ny]);
      right.unshift([p[0] - nx, p[1] - ny]);
    });
    const g = c.createLinearGradient(...path[0], ...path[n]);
    for (let k = 0; k <= 6; k++) g.addColorStop(k / 6, `color-mix(in srgb, ${colour} ${Math.round(alpha(k / 6) * 100)}%, transparent)`);
    c.fillStyle = g;
    c.beginPath();
    [...left, ...right].forEach((p, i) => (i ? c.lineTo(...p) : c.moveTo(...p)));
    c.closePath();
    c.fill();
  }

  function sized(canvas: HTMLCanvasElement, w: number, h: number, sharpest: number): CanvasRenderingContext2D | null {
    const scale = Math.min(sharpest, window.devicePixelRatio || 1);
    if (canvas.width !== Math.round(w * scale) || canvas.height !== Math.round(h * scale)) {
      canvas.width = Math.round(w * scale);
      canvas.height = Math.round(h * scale);
    }
    const c = canvas.getContext('2d');
    c?.setTransform(scale, 0, 0, scale, 0, 0);
    c?.clearRect(0, 0, w, h);
    return c;
  }

  /** the glow round a trail: ever fainter further out, as layers over one another */
  const GLOW = [2.9, 2.4, 1.9, 1.45, 1.1];
  let ember = '';
  let hot = '';
  function drawStill(now: Placed[]): void {
    if (!stage || !still) return;
    const css = getComputedStyle(stage);
    ember = css.getPropertyValue('--ember').trim();
    hot = css.getPropertyValue('--ember-hot').trim();
    const c = sized(still, stage.clientWidth, stage.clientHeight, 2);
    if (!c) return;
    const wide = form.compact ? 1 : 1.5;
    for (const t of now) {
      const through = t.limbs.filter((l) => !l.blocked).length;
      const stream = wide * Math.min(9, 4 + through * 1.1);
      for (const l of t.limbs) {
        const dim = l.blocked ? 0.3 : 1;
        const last = t.trunk.length === 0 ? stream * 0.45 : stream * 0.7;
        for (const k of GLOW) ribbon(c, l.path, (u) => k * (wide * 5.5 * (1 - u) ** 1.2 + last * u), ember, (u) => dim * (0.06 + 0.05 * u));
        ribbon(c, l.path, (u) => wide * 4 * (1 - u) + last * 0.7 * u, ember, (u) => dim * (0.26 + 0.26 * u));
      }
      if (t.trunk.length === 0) continue;
      const dim = through === 0 ? 0.3 : 1;
      // It starts as wide as one trail and swells as the others run into it.
      const swell = (u: number) => stream * (0.7 + 0.3 * Math.min(1, u * 6)) * (1 - u * 0.3);
      for (const k of GLOW) ribbon(c, t.trunk, (u) => k * swell(u), ember, () => dim * 0.1);
      ribbon(c, t.trunk, (u) => 0.8 * swell(u), ember, () => dim * 0.5);
      ribbon(c, t.trunk, (u) => stream * 0.36 * (1 - u * 0.3), hot, (u) => dim * (0.25 + 0.4 * u));
    }
  }

  function drawSparks(now: Placed[], time: number): void {
    if (!stage || !sparks) return;
    // Drawn 30 times a second, and glowing dots need no sharp edge: fewer pixels to fill on a big screen.
    const c = sized(sparks, stage.clientWidth, stage.clientHeight, form.compact ? 1.5 : 1);
    if (!c) return;
    const count = Math.max(6, Math.min(form.compact ? 16 : 26, Math.floor(150 / Math.max(1, now.reduce((n, t) => n + t.limbs.length, 0)))));
    now.forEach((t, k) => t.limbs.forEach((l, i) => {
      if (l.blocked) return;
      const path = [...l.path, ...t.trunk.slice(1)];
      for (const e of embers(count, k * 31 + i + 1, time)) {
        const f = e.at * (path.length - 1);
        const j = Math.min(path.length - 2, Math.floor(f));
        const [a, b] = [path[j], path[j + 1]];
        const long = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
        const side = e.beside * (form.compact ? 16 : 26);
        c.globalAlpha = e.glow;
        c.fillStyle = e.size > 1.3 ? hot : `color-mix(in srgb, ${hot} 45%, ${ember})`;
        c.beginPath();
        c.arc(a[0] + (b[0] - a[0]) * (f - j) - ((b[1] - a[1]) / long) * side, a[1] + (b[1] - a[1]) * (f - j) + ((b[0] - a[0]) / long) * side, e.size, 0, 7);
        c.fill();
      }
    }));
    c.globalAlpha = 1;
  }

  // The cards move without a new view: a row shrinks, a card turns, a hand opens.
  // Under reduced motion there is no frame loop, only a slow re-measure (and one at once on resize or scroll);
  // when motion is on, we pause the animation loop whenever the tab is hidden.
  $effect(() => {
    if (all.length === 0) {
      placed = [];
      return;
    }
    const animate = moving;
    let frame = 0;
    let was = '';
    const sync = (): void => {
      const now = place();
      const key = JSON.stringify([now, stage?.clientWidth, stage?.clientHeight, form.value]);
      if (key !== was) {
        was = key;
        placed = now;
        drawStill(now);
        if (!animate) drawSparks(now, 1);
      }
    };
    if (!animate) {
      const schedule = (): void => {
        cancelAnimationFrame(frame);
        frame = requestAnimationFrame(sync);
      };
      schedule();
      // A row or the board's split moves cards without any of the events below, so they are still measured now and then.
      const poll = setInterval(sync, 150);
      const ro = stage && typeof ResizeObserver !== 'undefined' ? new ResizeObserver(schedule) : null;
      if (ro && stage) ro.observe(stage);
      window.addEventListener('resize', schedule);
      stage?.addEventListener('scroll', schedule, { capture: true, passive: true });
      return () => {
        cancelAnimationFrame(frame);
        clearInterval(poll);
        ro?.disconnect();
        window.removeEventListener('resize', schedule);
        stage?.removeEventListener('scroll', schedule, { capture: true });
      };
    }
    let read = -Infinity;
    let drawn = -Infinity;
    const step = (ms: number): void => {
      frame = requestAnimationFrame(step);
      if (ms - read >= 150) {
        read = ms;
        sync();
      }
      // 30 a second is smooth for drifting embers and leaves a phone's battery alone.
      if (ms - drawn >= 32) {
        drawn = ms;
        drawSparks(placed, ms / 1000);
      }
    };
    const start = (): void => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(step);
    };
    const stop = (): void => {
      cancelAnimationFrame(frame);
      frame = 0;
    };
    const onVis = (): void => {
      if (document.visibilityState === 'hidden') stop();
      else start();
    };
    document.addEventListener('visibilitychange', onVis);
    if (document.visibilityState !== 'hidden') start();
    return () => {
      stop();
      document.removeEventListener('visibilitychange', onVis);
    };
  });
</script>

{#if all.length > 0}
  <div class="trails" data-attack-trails aria-hidden="true"><canvas bind:this={still}></canvas><canvas bind:this={sparks}></canvas></div>
  {#each placed as t (t.key)}
    {#if t.attack.power > 0}
      <span class="mark data" data-attack-mark={t.key} role="img" aria-label="{t.attack.power} power attacking" style:left="{t.mark[0]}px" style:top="{t.mark[1]}px">
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M13.5 1.5 14.5 2.5 6.9 10.1 8.3 11.5 7.2 12.6 5.2 10.6 2.6 13.9 2.1 13.4 5.4 10.8 3.4 8.8 4.5 7.7 5.9 9.1Z" /></svg>{t.attack.power}
      </span>
    {/if}
  {/each}
{/if}

<style>
  .trails { position: absolute; inset: 0; pointer-events: none; }
  canvas { position: absolute; inset: 0; width: 100%; height: 100%; }
  .mark {
    position: absolute;
    z-index: 11;
    translate: -50% -50%;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    padding: 1px 7px 1px 5px;
    border-radius: 99px;
    outline: 2px solid var(--felt-sunk);
    background: var(--ember);
    color: var(--felt-sunk);
    font-size: var(--t-14);
    font-weight: 700;
    line-height: 1.3;
    pointer-events: none;
  }
  .mark svg { width: 0.95em; height: 0.95em; fill: currentColor; }
</style>
