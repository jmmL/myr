<script lang="ts">
  import { layoutStore } from '../lib/layouts.svelte';
  import type { LessonLines, SeatInfo } from '../protocol';
  import LessonView from './LessonView.svelte';

  /** A lesson on the real board, from window.lesson. */
  const lesson = (window as unknown as { lesson: LessonLines }).lesson;
  const seats = [
    { seat: 0, name: 'You', colour: '#d4ad62', bot: false, human: true },
    { seat: 1, name: 'Bot', colour: '#4a8fd4', bot: true },
  ] as unknown as SeatInfo[];
  layoutStore.profile.panels.rail = 'hidden';
</script>

<div class="table rail-hidden" style="position:fixed;inset:0;overflow:hidden"><LessonView {lesson} {seats} seat={0} /></div>
