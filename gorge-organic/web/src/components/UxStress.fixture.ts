import { mount } from 'svelte';
import '../app.css';
import UxStressFixture from './UxStress.fixture.svelte';

mount(UxStressFixture, { target: document.querySelector('#fixture')! });
