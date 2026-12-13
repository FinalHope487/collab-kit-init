import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { resolve } from 'node:path';
import rule from '../skills/collab-kit-init/assets/lint-indexed-call.mjs';

// Use the consuming project's ESLint. The kit itself has no npm installation.
const { Linter } = createRequire(resolve(process.argv[2] ?? '.', 'package.json'))('eslint');
const linter = new Linter();
const config = {
  plugins: { kit: { rules: { 'indexed-call': rule } } },
  rules: { 'kit/indexed-call': 'warn' },
};
const bad = [
  'one.render(plan).every((x, i) => x === other.render(plan)[i])',
  'rows.map(function (x, n) { return solve(data)[n]; })',
  'rows.some((x, k) => x !== table.build(data.values)[k])',
];
const valid = [
  'const out = solve(data); rows.every((x, i) => out[i] === x)',
  'rows.map((x, i) => solve(x)[i])',
  'rows.map((x, i) => x.solve(data)[i])',
  'rows.map((x, i) => solve(data, i)[i])',
  'rows.map((x, i) => { const local = x.value; return solve(local)[i]; })',
  'rows.map((x, i) => { if (x) { const i = 0; return solve(data)[i]; } })',
  'rows.map((x, i) => solve(data++)[i])',
  'rows.map((x, i) => solve(next())[i])',
  '[1, 2, 3].every((x, i) => x === solve(data)[i])',
  'rows.map((x, i) => () => solve(data)[i])',
];
for (const code of [...bad, ...valid]) {
  const messages = linter.verify(code, config);
  assert.deepEqual(messages.map(m => [m.messageId, m.severity]),
    bad.includes(code) ? [['review', 1]] : [], code);
}
console.log('PASS', bad.length, 'warnings,', valid.length, 'clean');
