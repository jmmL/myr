import { mount } from 'svelte';
import '../app.css';
import BoardLinksFixture from './BoardLinks.fixture.svelte';

mount(BoardLinksFixture, { target: document.querySelector('#fixture')! });
