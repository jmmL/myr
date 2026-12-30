import path from 'node:path';
import { ESLint } from 'eslint';
import { describe, expect, it } from 'vitest';

const cwd = path.resolve(import.meta.dirname, '../..');

async function ruleIds(code: string, filePath = 'src/fake.svelte'): Promise<string[]> {
  const eslint = new ESLint({ cwd });
  const [result] = await eslint.lintText(code, { filePath });
  return result.messages.map((m) => m.ruleId ?? '');
}

describe('local ESLint rules', () => {
  it('flags a discarded requestAnimationFrame call inside $effect', async () => {
    const ids = await ruleIds('<script lang="ts">$effect(() => { requestAnimationFrame(() => {}); });</script>');
    expect(ids).toContain('local/no-discarded-raf');
  });

  it('allows requestAnimationFrame when its handle is captured for cleanup', async () => {
    const ids = await ruleIds(
      '<script lang="ts">$effect(() => { const id = requestAnimationFrame(() => {}); return () => cancelAnimationFrame(id); });</script>',
    );
    expect(ids).not.toContain('local/no-discarded-raf');
  });

  it('flags $state variables used only inside a single $effect', async () => {
    const ids = await ruleIds(
      '<script lang="ts">let raised = $state(false); $effect(() => { raised = false; const f = () => { if (!raised) raised = true; }; f(); });</script>',
    );
    expect(ids).toContain('local/no-effect-only-state');
  });

  it('allows a plain local let inside $effect', async () => {
    const ids = await ruleIds(
      '<script lang="ts">$effect(() => { let raised = false; const f = () => { if (!raised) raised = true; }; f(); });</script>',
    );
    expect(ids).not.toContain('local/no-effect-only-state');
  });

  it('allows $state read in the template', async () => {
    const ids = await ruleIds(
      '<script lang="ts">let count = $state(0); $effect(() => { count = 1; });</script><p>{count}</p>',
    );
    expect(ids).not.toContain('local/no-effect-only-state');
  });

  it('allows $state read in $derived', async () => {
    const ids = await ruleIds(
      '<script lang="ts">let flag = $state(false); const x = $derived(flag ? 1 : 0); $effect(() => { flag = true; });</script><p>{x}</p>',
    );
    expect(ids).not.toContain('local/no-effect-only-state');
  });

  it('allows $state written outside $effect and read inside it', async () => {
    const ids = await ruleIds(
      '<script lang="ts">let synced = $state(false); function init() { synced = true; } $effect(() => { if (synced) init(); });</script>',
    );
    expect(ids).not.toContain('local/no-effect-only-state');
  });
});
