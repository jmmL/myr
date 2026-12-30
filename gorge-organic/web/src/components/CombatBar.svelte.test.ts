import { describe, expect, it, vi } from 'vitest';
import { render } from 'svelte/server';
import type { Decision } from '../protocol';
import { SeatPanelState } from '../lib/seatpanel.svelte';
import CombatBar from './CombatBar.svelte';

vi.mock('../lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../lib/api')>()),
  postIntent: vi.fn(),
  fetchPending: vi.fn(),
}));

const ctx = { seat: 0, token: 'tok' };

const attackersDecision: Decision = {
  seq: 10, player: 0, kind: 'attackers', prompt: 'Declare attackers', min: 0, max: 2,
  options: [
    { index: 0, player: 1, kind: 'attacker', obj: 11, label: 'Grizzly Bears' },
    { index: 1, player: 1, kind: 'attacker', obj: 12, label: 'Hill Giant' },
  ],
};

const blockersDecision: Decision = {
  seq: 20, player: 0, kind: 'blockers', prompt: 'Declare blockers', min: 0, max: 1,
  options: [
    { index: 0, player: 0, kind: 'block', obj: 21, attacker: 31, label: 'Elvish Mystic blocks Thragtusk' },
  ],
};

describe('CombatBar', () => {
  it('attackers mode: three buttons that say what they do, and no words beside them', () => {
    const logic = new SeatPanelState('t1', 1, ctx, null, null);
    logic.adoptView(attackersDecision);
    const { html } = render(CombatBar, { props: { decision: blockersDecision, logic } });
    expect(html).not.toContain("You'd take");
    expect(html).toMatch(/>Confirm Blockers(<!--.*?-->)*<\/button>/);
    expect(html).toContain('data-no-blocks');
    expect(html).toContain('>No Blocks</button>');
    expect(html).toContain('data-submit');
    expect(html).not.toContain('data-attack-all');
  });

  it('displays error alert when logic.error is set and disables buttons when logic.busy is true', () => {
    const logic = new SeatPanelState('t1', 1, ctx, null, null);
    logic.adoptView(attackersDecision);
    logic.error = 'Server rejected declaration';
    logic.busy = true;
    const { html } = render(CombatBar, { props: { decision: attackersDecision, logic } });
    expect(html).toContain('role="alert"');
    expect(html).toContain('Server rejected declaration');
    const disabledCount = (html.match(/\sdisabled(?:=""|\b)/g) ?? []).length;
    expect(disabledCount).toBe(3); // Attack All, No Attack, Confirm Attackers
  });
});
