import { mount } from 'svelte';
import type { SeatPanelState } from '../lib/seatpanel.svelte';
import TableMenu from './TableMenu.svelte';

// The menu over a seat panel that only counts what Concede would post.
const counts = { conceded: 0 };
(window as unknown as { counts: typeof counts }).counts = counts;
const logic = {
  concedeOption: { index: 1 },
  active: { seq: 1 },
  busy: false,
  confirming: false,
  click: () => {},
  confirmConcede: () => (counts.conceded += 1),
} as unknown as SeatPanelState;
mount(TableMenu, { target: document.getElementById('app')!, props: { logic, onOpenLog: () => {}, onOpenOptions: () => {} } });
