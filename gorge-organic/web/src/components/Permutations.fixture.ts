import { mount } from 'svelte';
import '../app.css';
import Permutations from './Permutations.fixture.svelte';

mount(Permutations, { target: document.querySelector('#fixture')! });
