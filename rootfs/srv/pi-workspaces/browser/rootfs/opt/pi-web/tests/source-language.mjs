import fs from 'node:fs/promises';
import path from 'node:path';

// Source policy only: never traverse conversations, uploads, sessions or runtimes.
const root = path.resolve(import.meta.dirname, '..');
const roots = ['server', 'public', 'tests', 'docs', 'deploy'];
const extensions = /\.(?:ts|js|mjs|cjs|css|html|md|json|sh|service)$/;
const cyrillic = /\p{Script_Extensions=Cyrillic}/u;
let failures = 0;
async function inspect(relative) {
  const absolute = path.join(root, relative);
  const stat = await fs.lstat(absolute);
  if (stat.isSymbolicLink()) return;
  if (stat.isDirectory()) {
    if (path.basename(relative) === 'vendor') return;
    for (const entry of (await fs.readdir(absolute)).sort()) await inspect(path.join(relative, entry));
  } else if (extensions.test(relative)) {
    const lines = (await fs.readFile(absolute, 'utf8')).split('\n');
    lines.forEach((line, index) => {
      if (!cyrillic.test(line)) return;
      console.error(`${relative}:${index + 1}: Cyrillic is not allowed in maintained source`);
      failures++;
    });
  }
}
// Explicit paths support incremental cleanup; no arguments checks all maintained source.
const targets = process.argv.slice(2);
for (const relative of targets.length ? targets : [...roots, 'AGENTS.md', 'README.md', 'RESTORE.md', 'INTERACTIVE-CARDS.md']) {
  if (path.isAbsolute(relative) || relative.split(/[\\/]/).includes('..')) throw new Error('Expected a project-relative source path');
  await inspect(relative);
}
if (failures) {
  console.error(`Source language check failed: ${failures} lines contain Cyrillic.`);
  process.exitCode = 1;
} else {
  console.log('Source language check passed.');
}
