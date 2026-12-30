import js from '@eslint/js';
import ts from 'typescript-eslint';
import svelte from 'eslint-plugin-svelte';
import globals from 'globals';

function isCallee(node, name, prop) {
  if (!node) return false;
  if (prop === undefined) return node.type === 'Identifier' && node.name === name;
  return (
    node.type === 'MemberExpression' &&
    !node.computed &&
    node.object.type === 'Identifier' &&
    node.object.name === name &&
    node.property.type === 'Identifier' &&
    node.property.name === prop
  );
}

function enclosingEffectCall(ancestors) {
  for (let i = ancestors.length - 1; i >= 0; i -= 1) {
    const a = ancestors[i];
    if (a.type === 'CallExpression' && (isCallee(a.callee, '$effect') || isCallee(a.callee, '$effect', 'pre'))) {
      return a;
    }
  }
  return null;
}

const localPlugin = {
  rules: {
    'no-discarded-raf': {
      meta: {
        type: 'problem',
        docs: { description: 'Require capturing requestAnimationFrame handles for cleanup.' },
        schema: [],
      },
      create(context) {
        return {
          CallExpression(node) {
            const c = node.callee;
            const isRaf =
              (c.type === 'Identifier' && c.name === 'requestAnimationFrame') ||
              (c.type === 'MemberExpression' && !c.computed && c.property.type === 'Identifier' && c.property.name === 'requestAnimationFrame');
            if (isRaf && node.parent?.type === 'ExpressionStatement') {
              context.report({
                node,
                message: 'Capture the requestAnimationFrame handle so it can be cancelled on cleanup.',
              });
            }
          },
        };
      },
    },
    'no-effect-only-state': {
      meta: {
        type: 'problem',
        docs: { description: 'Disallow $state variables only referenced inside one $effect.' },
        schema: [],
      },
      create(context) {
        return {
          VariableDeclarator(node) {
            if (node.id.type !== 'Identifier' || !node.init || node.init.type !== 'CallExpression') return;
            const c = node.init.callee;
            if (!isCallee(c, '$state') && !isCallee(c, '$state', 'raw')) return;
            const vars = context.sourceCode.getDeclaredVariables(node);
            if (vars.length !== 1) return;
            const refs = vars[0].references.filter((r) => r.identifier !== node.id);
            if (refs.length === 0) return;
            let effect = null;
            for (const ref of refs) {
              const ancestors = context.sourceCode.getAncestors(ref.identifier);
              const hit = enclosingEffectCall(ancestors);
              if (hit === null) return;
              if (effect === null) effect = hit;
              else if (effect !== hit) return;
            }
            context.report({
              node: node.id,
              message: `$state variable '${node.id.name}' is only used inside one $effect; use a plain 'let' so writing it cannot self-retrigger the effect.`,
            });
          },
        };
      },
    },
  },
};

export default ts.config(
  js.configs.recommended,
  ...ts.configs.recommended,
  ...svelte.configs['flat/recommended'],
  { languageOptions: { globals: { ...globals.browser } } },
  // eslint-plugin-svelte's recommended config also parses .svelte.ts/.svelte.js
  // "Svelte module" files (Svelte 5 rune stores) with svelte-eslint-parser, but
  // doesn't wire a nested TS parser for them the way it does for .svelte SFCs —
  // without this they fail to parse (e.g. `import type { ... }`). Task 19 is
  // the first to add such a file (session.svelte.ts, tables.svelte.ts).
  { files: ['**/*.svelte', '**/*.svelte.ts', '**/*.svelte.js'], languageOptions: { parserOptions: { parser: ts.parser } } },
  {
    rules: {
      '@typescript-eslint/no-explicit-any': 'error',
      // core no-undef is off for TS, which is typescript-eslint's own
      // documented guidance: tsc already reports an undefined identifier, and
      // no-undef cannot see TYPE-position names, so it false-positives on
      // every DOM lib type used only in an annotation or assertion (here:
      // FeedbackButton's `as DisplayMediaStreamOptions`, which exists only
      // because the shipped TS lib lags the spec). Leaving it on would push
      // authors to delete correct type assertions to satisfy a linter that
      // does not understand them. svelte-check/tsc remain the real gate.
      'no-undef': 'off',
      // An argument named with a leading underscore is deliberately unused:
      // it documents a parameter kept for call-shape parity with a sibling
      // (castable.ts's `_decision`, which exists so the signature matches
      // autopilot.ts's actionables). Vars and caught errors stay strict --
      // only the args pattern is relaxed, so a genuinely dead local is still
      // an error.
      '@typescript-eslint/no-unused-vars': ['error', { argsIgnorePattern: '^_' }],
    },
  },
  // Browser tests must attach to the global setup fixture. This prevents a
  // copied test from silently adding another Vite server or Chromium process.
  {
    files: ['src/**/*.test.ts'],
    rules: {
      'no-restricted-imports': ['error', {
        paths: [
          { name: 'vite', importNames: ['createServer'], message: 'use the shared browser test fixture' },
          { name: 'playwright', importNames: ['chromium'], message: 'use sharedBrowser from src/test/browser' },
        ],
      }],
    },
  },
  {
    files: ['src/**/*.ts', 'src/**/*.js', 'src/**/*.svelte'],
    ignores: ['src/**/*.test.ts'],
    plugins: { local: localPlugin },
    rules: {
      'local/no-discarded-raf': 'error',
    },
  },
  {
    files: ['src/**/*.svelte'],
    plugins: { local: localPlugin },
    rules: {
      'local/no-effect-only-state': 'error',
    },
  },
  { ignores: ['dist/', 'node_modules/', '../server/gorged/webdist/', 'src/protocol.ts'] },
);
