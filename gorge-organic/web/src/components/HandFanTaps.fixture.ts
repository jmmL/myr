import { mount } from 'svelte';
import '../app.css';
import HandFanTapsFixture from './HandFanTaps.fixture.svelte';

// The fixture reads ?case itself, so the case is a plain URL value rather than
// a reactive prop referenced in a one-time initializer.
mount(HandFanTapsFixture, { target: document.querySelector('#fixture')! });
