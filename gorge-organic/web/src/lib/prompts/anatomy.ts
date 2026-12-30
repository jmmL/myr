import type { CardView, Decision, View } from '../../protocol';
import { findCardAnywhere } from '../board';
import { sourceStackOf } from '../prompt';
import { arrangeDestination } from '../arrange';
import { mulliganPhase } from './decision';
import { isManaSacrificeAsk } from './castmana';
import { rendererFor, type RendererKind } from './renderer';
import { promptWords } from './words';
import { damageWords } from './damage';

/**
 * anatomy.ts is the prompt anatomy's words: the source
 * line, the serif title that asks the question, and the one plain-language
 * line saying what happens. Every fact comes from the wire — the decision's
 * kind/min/max/source/target_effect and the view's stack and cards — so the
 * client derives no rules. The server's own `prompt` text stays the
 * authority where it IS the question (a `choose`, a `replacement`, a kind
 * this module does not know), and is shown as the plain line under a
 * kind-level title everywhere else.
 */

export interface PromptSource {
  /** The source card, when the view shows it (its art is the dock banner). */
  card: CardView | null;
  /** The source line, e.g. "Mira's Rhystic Study · triggered ability". */
  line: string;
}

export interface Anatomy {
  renderer: RendererKind;
  source: PromptSource | null;
  title: string;
  plain: string | null;
}

const WORDS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'];
/** countWord spells small counts the way card text does ("Choose two"). */
export function countWord(n: number): string {
  return WORDS[n] ?? String(n);
}

/** possessive names a seat as the viewer reads it: "Your" for the viewer, "Mira's" otherwise. */
function owner(view: View, seat: number | undefined | null): string | null {
  if (seat === undefined || seat === null) return null;
  if (seat === view.viewer) return 'Your';
  const name = view.players.find((p) => p.seat === seat)?.name;
  return name ? `${name}'s` : null;
}

/** firstType is a card's leading card type in lower case ("instant", "creature"), for the source line. */
function firstType(card: CardView | null | undefined): string | null {
  if (!card) return null;
  const main = card.types.split(/\s+[—-]\s+/)[0] ?? '';
  const words = main.split(/\s+/).filter((w) => !['Legendary', 'Basic', 'Snow', 'World', 'Tribal', 'Kindred'].includes(w));
  return words.length > 0 ? words[words.length - 1].toLowerCase() : null;
}

/**
 * promptSource resolves the source line and card. A stack source names its
 * controller, its name and what kind of thing is asking ("instant you're
 * casting", "triggered ability", "activated ability"); a board or hand
 * source names its controller and name; an unknown source is null and the
 * line is omitted rather than guessed.
 */
export function promptSource(d: Decision, view: View): PromptSource | null {
  if (d.source === undefined || d.source === 0) return null;
  const stack = sourceStackOf(d, view);
  if (stack) {
    const card = stack.card ?? findCardAnywhere(view, stack.source ?? stack.id);
    const who = owner(view, stack.controller);
    let cause: string | null = null;
    if (stack.kind === 'trigger') cause = 'triggered ability';
    else if (stack.kind === 'ability') cause = 'activated ability';
    else if (stack.kind === 'spell') {
      const t = firstType(stack.card ?? card);
      cause = stack.controller === view.viewer ? `${t ?? 'spell'} you're casting` : t ?? 'spell';
    }
    const name = who ? `${who} ${stack.name}` : stack.name;
    return { card: card ?? null, line: cause ? `${name} · ${cause}` : name };
  }
  const card = findCardAnywhere(view, d.source);
  if (!card) return null;
  const who = owner(view, card.controller);
  return { card, line: who ? `${who} ${card.name}` : card.name };
}

/** countPhrase is "a target", "two targets", "up to two targets" or "one to three targets". */
function countPhrase(d: Decision, noun: string, plural = `${noun}s`): string {
  const unit = (n: number) => (n === 1 ? noun : plural);
  if (d.min === d.max) return d.min === 1 ? `a ${noun}` : `${countWord(d.min)} ${unit(d.min)}`;
  if (d.min === 0) return `up to ${countWord(d.max)} ${unit(d.max)}`;
  return `${countWord(d.min)} to ${countWord(d.max)} ${plural}`;
}

/** effectSentence reads a target decision's host-independent effect (target_effect) as one plain sentence, or null. */
function effectSentence(d: Decision): string | null {
  const e = d.target_effect;
  if (!e) return null;
  const amount = e.damage?.amount;
  if (typeof amount === 'number' && amount > 0) return `Deals ${amount} damage to ${d.max > 1 ? 'the targets' : 'the target'}.`;
  const removal = e.removal?.kind;
  switch (removal) {
    case 'destroy': return 'Destroys the target.';
    case 'exile': return 'Exiles the target.';
    case 'bounce': return "Returns the target to its owner's hand.";
    case 'sacrifice': return 'The target is sacrificed.';
    default: return null;
  }
}

/** sentence tidies server text into one line ending with a full stop. */
function sentence(text: string | null | undefined): string | null {
  const t = promptWords(text ?? '').trim();
  if (t === '') return null;
  return /[.?!]$/.test(t) ? t : `${t}.`;
}

/** afterDash is the part of a "question — label" prompt after its em dash (the trigger's own description), or null. */
function afterDash(text: string): string | null {
  const at = text.indexOf(' — ');
  return at < 0 ? null : text.slice(at + 3).trim() || null;
}

/** saysModes: the text only lists the modes the buttons under it already say, or leaves their place empty ("…, ABILITY"). */
function saysModes(text: string | null, d: Decision): boolean {
  if (text === null) return false;
  if (/\bABILITY\b/.test(text)) return true;
  return /^choose\b/i.test(text) && d.options.every((o) => text.includes(o.label.replace(/\.$/, '')));
}

/** the longest ability text the dock quotes under a choose prompt; the stack shows the rest */
const MAX_WHY = 400;

/** promptAnatomy is the dock's words for one decision. */
export function promptAnatomy(d: Decision, view: View): Anatomy {
  const renderer = rendererFor(d, view);
  const source = promptSource(d, view);
  const srcName = source?.card?.name ?? null;
  const stackText = sourceStackOf(d, view)?.text?.trim() || null;
  let title = promptWords(d.prompt);
  let plain: string | null = null;
  switch (renderer) {
    case 'target': {
      title = `Choose ${countPhrase(d, 'target')}`;
      plain = effectSentence(d) ?? sentence(stackText);
      break;
    }
    case 'divide': {
      title = `Divide ${d.divide_total} among targets`;
      plain = effectSentence(d) ?? sentence(stackText);
      break;
    }
    case 'damage':
      ({ title, plain } = damageWords(d, view));
      break;
    case 'attackers':
      title = 'Declare attackers';
      break;
    case 'blockers':
      title = 'Declare blockers';
      break;
    case 'mulligan': {
      const m = mulliganPhase(d);
      if (m?.phase === 'bottom') {
        title = `Put ${d.min === 1 ? 'a card' : `${countWord(d.min)} cards`} on the bottom`;
      } else {
        title = 'Keep this hand?';
        plain = sentence(d.prompt);
      }
      break;
    }
    case 'arrange': {
      const n = d.options.length;
      const verb = /^\s*scry/i.test(d.prompt) ? 'Scry' : /^\s*surveil/i.test(d.prompt) ? 'Surveil' : null;
      title = verb ? `${verb} ${n}` : `Order the top ${n === 1 ? 'card' : `${countWord(n)} cards`}`;
      plain = verb
        ? `First picked goes on top, the rest to ${arrangeDestination(d)}.`
        : 'First picked goes on top.';
      break;
    }
    case 'discard':
      title = `Choose ${countPhrase(d, 'card')} to discard`;
      plain = /^(Choose|Discard) [\w ]+$/.test(promptWords(d.prompt)) ? null : sentence(d.prompt);
      break;
    case 'search':
      title = 'Search your library';
      plain = `Choose ${countPhrase(d, 'card')}.`;
      break;
    case 'name':
      title = 'Name a card';
      break;
    case 'payment':
      title = srcName ? `Pay for ${srcName}` : 'Pay the mana cost';
      break;
    case 'castmana':
      if (isManaSacrificeAsk(d, view)) {
        title = promptWords(d.prompt);
      } else {
        title = srcName ? `Pay mana for ${srcName}` : 'Activate mana abilities';
      }
      break;
    case 'priority':
      plain = null;
      break;
    case 'list':
      switch (d.kind) {
        case 'modes': {
          const pay = d.options.find((o) => o.mode === 'unless_pay');
          if (pay) {
            // A payment ("Pay 3 life" / "Don't pay") is a question, not a
            // list of modes. As a permanent enters there is no stack object
            // to quote, and the prompt is the permanent's own text.
            title = `${promptWords(pay.label).split(' — ')[0]}?`;
            plain = sentence(stackText) ?? sentence(d.prompt);
            break;
          }
          title = d.min === d.max ? `Choose ${countWord(d.min)}` : d.min === 0 ? `Choose up to ${countWord(d.max)}` : `Choose ${countWord(d.min)} to ${countWord(d.max)}`;
          plain = d.repeatable
            ? 'You may choose the same mode more than once.'
            : d.min === d.max && d.min > 1 ? `Pick exactly ${countWord(d.min)} different modes.` : saysModes(stackText, d) ? null : sentence(stackText);
          break;
        }
        case 'trigger_order':
          title = 'Order your triggers';
          plain = 'First picked resolves last.';
          break;
        case 'trigger_optional':
          title = srcName ? `Use ${srcName}'s ability?` : 'Use this optional ability?';
          plain = sentence(afterDash(d.prompt)) ?? sentence(d.prompt);
          break;
        case 'commander_zone':
          title = srcName ? `Return ${srcName} to the command zone?` : 'Return to the command zone?';
          plain = sentence(d.prompt);
          break;
        case 'starting_player':
          // The server's prompt is the heading: "You won the toss. Choose
          // who takes the first turn." after a toss, or "Choose who takes
          // the first turn." for a Bo3 game's chooser (the previous game's
          // loser), who won no toss.
          title = d.prompt || 'Who plays first?';
          plain = null;
          break;
        case 'replacement':
          title = 'Choose which applies first';
          plain = sentence(d.prompt);
          break;
        default:
          // choose and any kind this module does not know: the server's
          // prompt IS the question. What is asking (the resolving ability's
          // own words) goes under it, so "Pay 2 energy?" says what for.
          plain = [
            d.max > 1 || d.min !== 1 ? `Choose ${countPhrase(d, 'option')}.` : null,
            stackText !== null && stackText.length <= MAX_WHY ? sentence(stackText) : null,
          ].filter(Boolean).join(' ') || null;
      }
      break;
  }
  return { renderer, source, title, plain: plain === title ? null : plain };
}

/**
 * selectionStatus is the footer's live count for a multi-pick decision
 * ("2 of 2 chosen"); null for a single-click ask, where the click is the
 * answer and a count would say nothing.
 */
export function selectionStatus(d: Decision, picked: number): string | null {
  if (d.min === 1 && d.max === 1) return null;
  if (d.min === d.max) return `${picked} of ${d.max} chosen`;
  if (d.min === 0) return `${picked} chosen · up to ${d.max}`;
  return `${picked} chosen · ${d.min}–${d.max}`;
}

/** What picking an option of each kind does, for the button that sends several of them. */
const PICK_VERBS: Record<string, string> = { discard: 'Discard', sacrifice: 'Sacrifice', exile: 'Exile', search: 'Take', target: 'Target' };

/**
 * submitLabel is what the commit button says: exactly what pressing it does
 * ("Confirm Attackers", "Discard 1", "Target Bear"), or what is still missing
 * ("Choose 1 More"). Never a bare Confirm or Done.
 */
export function submitLabel(d: Decision, picked: readonly number[]): string {
  const n = picked.length;
  const chosen = picked.flatMap((i) => d.options.find((o) => o.index === i) ?? []);
  if (n < d.min) {
    if (d.kind === 'trigger_order' || d.kind === 'arrange') return `Put ${d.min - n}${n > 0 ? ' More' : ''} in Order`;
    return n > 0 ? `Choose ${d.min - n} More` : `Choose ${d.min}`;
  }
  switch (d.kind) {
    case 'attackers': return 'Confirm Attackers';
    case 'blockers': return 'Confirm Blockers';
    case 'target':
      if (n === 0) return 'No Targets';
      return n === 1 && chosen[0] ? `Target ${chosen[0].label}` : `Target ${n}`;
    case 'trigger_order': return 'Use This Order';
    case 'arrange': {
      const rest = d.options.length - n;
      if (rest === 0) return n === 1 ? 'Keep It on Top' : 'Use This Order';
      if (n > 0) return `Keep ${n} on Top`;
      const all = rest === 1 ? 'It' : 'All';
      switch (d.options[0]?.kind) {
        case 'graveyard': return `Put ${all} in the Graveyard`;
        case 'exile': return `Exile ${all}`;
        case 'hand': return `Put ${all} in Your Hand`;
        default: return `Put ${all} on the Bottom`;
      }
    }
  }
  const kinds = new Set(d.options.filter((o) => o.kind !== 'concede').map((o) => o.kind));
  const verb = (kinds.size === 1 ? PICK_VERBS[[...kinds][0]] : undefined) ?? 'Choose';
  if (n === 0) return `${verb} None`;
  if (d.kind === 'modes' && verb === 'Choose') return `Choose ${n === 1 ? 'This' : `These ${n}`}`;
  return `${verb} ${n}`;
}
