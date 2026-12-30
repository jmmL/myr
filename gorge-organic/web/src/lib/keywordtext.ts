/**
 * keywordText turns one wire keyword line into what a player reads, or null to
 * hide it. The engines send the card script's keyword lines as they are: a
 * parameter after a colon ("Kicker:2 G", "Ward:2") and the script's internal
 * lines (a lower-case or run-together head such as "etbCounter:P1P1:2:...",
 * "AlternateAdditionalCost:Sac<1/Creature>:3 B", "MayEffectFromOpeningHand")
 * that are no keyword at all. The internal ones are dropped (the rule text is on
 * the card), and a mana parameter is written in braces ("Kicker {2}{G}").
 */
export function keywordText(line: string): string | null {
  const parts = line.split(':');
  const head = parts[0].trim();
  if (head === '' || head[0] !== head[0].toUpperCase() || /[$<>|]|[a-z][A-Z]/.test(head)) return null;
  if (parts.length === 1) return head;
  const param = parts.slice(1).join(':').trim();
  if (/[$|<>/]/.test(param)) return head;
  const mana = /^(?:[0-9]+|[WUBRGCXS])(?: (?:[0-9]+|[WUBRGCXS]))*$/;
  return mana.test(param) ? `${head} ${param.split(' ').map((p) => `{${p}}`).join('')}` : `${head} ${param}`;
}

/** keywordTexts is keywordText over a list: hidden lines dropped, repeats merged. */
export function keywordTexts(lines: readonly string[] | undefined | null): string[] {
  return [...new Set((lines ?? []).map(keywordText).filter((k): k is string => k !== null))];
}
