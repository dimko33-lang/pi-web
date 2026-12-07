// Feed Pi's native per-run credential from a pipe, not argv, env, a mounted file or an auth socket.
import { readSync } from 'node:fs';
import { setupCli } from '/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist/cli/setup.js';
import { main } from '/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist/main.js';

const frame = Buffer.alloc(8193);
let size = 0;
for (; size < frame.length; size++) {
  if (readSync(0, frame, size, 1, null) !== 1) break;
  if (frame[size] === 10) break;
}
if (!size || size === frame.length || frame[size] !== 10) throw new Error('Invalid Pi credential frame');
const key = frame.toString('utf8', 0, size);
frame.fill(0);
if (/[\x00-\x20\x7f]/.test(key)) throw new Error('Invalid Pi credential');
setupCli();
try {
  await main([...process.argv.slice(2), '--api-key', key]);
} catch {
  // Pi credential-synchronization errors can carry a credential object.
  process.stderr.write('Pi runtime did not start or finish.\n');
  process.exitCode = 1;
}
