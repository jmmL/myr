import type { Decision } from '../protocol';

/** overTargets says whether the question's options are targets. A redirect is an ordinary choice on the wire; only its prompt says so. */
export function overTargets(d: Pick<Decision, 'kind' | 'prompt'>): boolean {
  return d.kind === 'target' || (d.kind === 'choose' && d.prompt.startsWith('Choose new target'));
}

/** showAsking names the pending question's kind on the page, for app.css: what can be a target has a colour of its own. */
export function showAsking(d: Pick<Decision, 'kind' | 'prompt'> | null): void {
  const page = document.documentElement;
  if (d && overTargets(d)) page.dataset.asking = 'target';
  else delete page.dataset.asking;
}
