import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import { execFile, spawn } from 'node:child_process';
import { promisify } from 'node:util';
import { once } from 'node:events';
import { createSourceArchive } from '../server/source-archive.ts';

const exec = promisify(execFile);
const root = path.resolve(import.meta.dirname, '..');
const temp = await fs.mkdtemp(path.join(os.tmpdir(), 'pi-web-archive-test-'));
let archive;
try {
  const fixture = path.join(temp, 'fixture');
  await fs.mkdir(fixture);
  for (const name of ['server', 'public', 'tests', 'deploy', 'docs', 'package.json', 'package-lock.json', 'models.json', 'AGENTS.md', 'README.md', 'INTERACTIVE-CARDS.md', 'RESTORE.md', 'start.sh']) await fs.cp(path.join(root, name), path.join(fixture, name), { recursive: true });
  await fs.mkdir(path.join(fixture, 'data'));
  await fs.writeFile(path.join(fixture, 'data/settings.json'), JSON.stringify({ memory: true, root: false, systemPrompt: true, customPrompt: 'PRIVATE_SENTINEL', character: 'PRIVATE_SENTINEL' }));
  for (const name of ['chat.json', 'auth.json', 'chat-thinking.json']) await fs.writeFile(path.join(fixture, 'data', name), 'PRIVATE_SENTINEL');
  await fs.mkdir(path.join(fixture, 'data/uploads'));
  await fs.writeFile(path.join(fixture, 'data/uploads/private.txt'), 'PRIVATE_SENTINEL');
  await fs.writeFile(path.join(fixture, '.env'), 'PRIVATE_SENTINEL');
  await fs.writeFile(path.join(fixture, 'server/old.ts.bak'), 'PRIVATE_SENTINEL');
  await fs.symlink(path.join(fixture, '.env'), path.join(fixture, 'server/secret.ts'));
  archive = await createSourceArchive(fixture);
  const { stdout } = await exec('tar', ['-tzf', archive.file]);
  assert.ok(stdout.includes('pi-web/RESTORE.md'));
  assert.ok(stdout.includes('pi-web/server/main.ts'));
  assert.ok(stdout.includes('pi-web/docs/ARCHITECTURE.md'));
  assert.ok(stdout.includes('pi-web/public/chat.html'));
  assert.ok(!stdout.includes('pi-web/public/lab2.html'));
  assert.ok(stdout.includes('pi-web/public/vendor/katex/'));
  assert.ok(!/node_modules|\/sessions\/|\/uploads\/|chat\.json|auth\.json|\.env|old\.ts\.bak|secret\.ts/.test(stdout));
  const extracted = path.join(temp, 'restored');
  await fs.mkdir(extracted);
  await exec('tar', ['-xzf', archive.file, '-C', extracted]);
  const app = path.join(extracted, 'pi-web');
  assert.deepEqual(JSON.parse(await fs.readFile(path.join(app, 'data/settings.json'), 'utf8')), { memory: true, systemPrompt: true, root: false });
  await exec('npm', ['ci', '--omit=dev', '--ignore-scripts', '--no-audit', '--no-fund'], { cwd: app, timeout: 120000 });
  const child = spawn(process.execPath, ['--import', 'tsx', 'server/main.ts'], { cwd: app, env: { ...process.env, PORT: '0', PI_WEB_PASSWORD: '', PI_WEB_PASSWORD_HASH: '' }, stdio: ['ignore', 'pipe', 'pipe'] });
  try {
    const result = await Promise.race([once(child.stdout, 'data'), once(child, 'exit').then(() => { throw new Error('Restored server exited before listening'); }), new Promise((_, reject) => setTimeout(() => reject(new Error('Restore startup timed out')), 15000).unref())]);
    assert.ok(result[0].toString().includes('http://127.0.0.1:0/'));
  } finally { child.kill('SIGTERM'); await once(child, 'exit'); }
  console.log(`Source backup passed: runtime/secret exclusion, extraction, fresh npm ci and restored server startup; archive ${(await fs.stat(archive.file)).size} bytes.`);
} finally { if (archive) await archive.cleanup(); await fs.rm(temp, { recursive: true, force: true }); }
