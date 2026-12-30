import { mount } from 'svelte';
import '../app.css';
import CardArtFixture from './CardArt.fixture.svelte';

mount(CardArtFixture, { target: document.querySelector('#fixture')! });
