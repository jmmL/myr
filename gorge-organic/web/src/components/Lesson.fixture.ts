import { mount } from 'svelte';
import '../app.css';
import LessonFixture from './Lesson.fixture.svelte';

mount(LessonFixture, { target: document.querySelector('#fixture')! });
