import type { CombatTag } from './prompts/combat';

/**
 * combatboard is the table-wide state for declaring blocks on the board:
 * which attacker (or blocker) the player has clicked first, and the letter
 * badges the tiles wear. Table.svelte owns the decision and the seat panel,
 * so it installs the click handler and recomputes the tags; CardTile only
 * reads its own tag and forwards face clicks.
 */
class CombatBoard {
  /** the attacker clicked first, waiting for a blocker */
  attacker = $state<number | null>(null);
  /** the blocker clicked first, waiting for an attacker */
  blocker = $state<number | null>(null);
  /** the decision seq the armed state belongs to */
  seq = $state<number | null>(null);
  tags = $state<Map<number, CombatTag>>(new Map());
  /** installed by the table while a blockers decision is pending; true when the click was used */
  handler: ((obj: number) => boolean) | null = null;

  click(obj: number): boolean {
    return this.handler ? this.handler(obj) : false;
  }

  reset(seq: number | null = null): void {
    this.attacker = null;
    this.blocker = null;
    this.seq = seq;
  }
}

export const combatBoard = new CombatBoard();
