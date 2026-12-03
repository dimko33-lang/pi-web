import { createHash } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';

// Source policy only: never traverse conversations, uploads, sessions or runtimes.
const root = path.resolve(import.meta.dirname, '..');
const roots = ['server', 'public', 'tests', 'docs', 'deploy'];
const extensions = /\.(?:ts|js|mjs|cjs|css|html|md|json|sh|service)$/;
const cyrillic = /\p{Script_Extensions=Cyrillic}/u;
// Preserve the existing external navigation labels and quoted speech examples exactly.
const retained = new Map([
  ['public/chat.html', 'cc4b765591ba7826246a37947cde4a543eb531de26c3531aab5f66108664ec5b'],
  ['server/handbook/voice-input.md', '036ec679f47899a9561b298ea56269479ecabd816d7f222e21ea1bb97d818bd6'],
  ['server/handbook/voice-output.md', 'e4dfc3e2bb09ab7f791004245295c1f3d4507c29f56882497a1d50852379c7eb'],
]);
let failures = 0;
async function inspect(relative, optional = false) {
  const absolute = path.join(root, relative);
  const stat = await fs.lstat(absolute).catch(error => {
    if (!optional || error.code !== 'ENOENT') throw error;
  });
  if (!stat) return;
  if (stat.isSymbolicLink()) return;
  if (stat.isDirectory()) {
    if (path.basename(relative) === 'vendor') return;
    for (const entry of (await fs.readdir(absolute)).sort()) await inspect(path.join(relative, entry));
  } else if (extensions.test(relative)) {
    const lines = (await fs.readFile(absolute, 'utf8')).split('\n');
    lines.forEach((line, index) => {
      if (!cyrillic.test(line)) return;
      // The installed reader link has a rendered SITE_HOST instead of the template token.
      const source = relative === 'public/chat.html'
        ? line.replace(/(href="https:\/\/)[a-z0-9.-]+(\/nikita\/")/, '$1@@SITE_HOST@@$2')
        : line;
      if (retained.get(relative) === createHash('sha256').update(source).digest('hex')) return;
      console.error(`${relative}:${index + 1}: Cyrillic is not allowed in maintained source`);
      failures++;
    });
  }
}
// Explicit paths support incremental cleanup; no arguments checks all maintained source.
const targets = process.argv.slice(2);
for (const relative of targets.length ? targets : [...roots, 'AGENTS.md', 'README.md', 'RESTORE.md', 'INTERACTIVE-CARDS.md']) {
  if (path.isAbsolute(relative) || relative.split(/[\\/]/).includes('..')) throw new Error('Expected a project-relative source path');
  await inspect(relative, !targets.length && ['docs', 'AGENTS.md'].includes(relative));
}
if (failures) {
  console.error(`Source language check failed: ${failures} lines contain Cyrillic.`);
  process.exitCode = 1;
} else {
  console.log('Source language check passed.');
}
