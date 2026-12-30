import { formOf, type Form } from './formfactor';

/**
 * The live form factor. `value` is reactive for components; the same word is
 * kept on <html data-form> so a stylesheet can key on it without a second
 * set of breakpoints. A server render (no window) is always 'desk'.
 */
class FormFactor {
  value = $state<Form>('desk');
  /** either phone form */
  readonly compact = $derived(this.value !== 'desk');

  constructor() {
    if (typeof window === 'undefined' || typeof document === 'undefined') return;
    this.read();
    window.addEventListener('resize', () => this.read());
  }

  private read(): void {
    this.value = formOf(window.innerWidth, window.innerHeight);
    document.documentElement.dataset.form = this.value;
  }
}

export const form = new FormFactor();
