#!/usr/bin/env node
import { readFile, realpath } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const usage = 'Usage: pi-openai status | use pro|plus | enroll-plus /path/to/temporary/auth.json';
const slots = { pro: 'openai@pro', plus: 'openai@plus' };
const other = plan => plan === 'pro' ? 'plus' : 'pro';
const isOAuth = credential => credential?.type === 'oauth' &&
  ['access', 'refresh', 'clientId'].every(key => typeof credential[key] === 'string' && credential[key].length > 0) &&
  Number.isFinite(credential.expires);

function subject(credential) {
  try {
    const parts = credential.access.split('.');
    if (parts.length !== 3) return;
    const { iss, sub } = JSON.parse(Buffer.from(parts[1], 'base64url').toString('utf8'));
    if (typeof iss === 'string' && iss && typeof sub === 'string' && sub) return `${iss}\n${sub}`;
  } catch { /* An opaque access token has no subject to compare. */ }
}

function sameAccount(a, b) {
  const id = subject(a);
  return a.access === b.access || a.refresh === b.refresh || (id && id === subject(b));
}

async function main([command, value, ...extra]) {
  if (extra.length || !((command === 'status' && value === undefined) ||
    (command === 'use' && Object.hasOwn(slots, value)) || (command === 'enroll-plus' && value))) {
    throw new SafeError(usage);
  }
  const dist = process.env.PI_OPENAI_DIST ??
    '/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist';
  const loadPi = relative => import(pathToFileURL(join(dist, relative)).href);
  const { getAgentDir } = await loadPi('config.js');
  const { FileAuthStorageBackend } = await loadPi('core/auth-storage.js');
  // Refuse to create an auth store or select a different one from the owner's terminal Pi.
  const authPath = await realpath(join(getAgentDir(), 'auth.json')).catch(() => {
    throw new SafeError('The Pi auth.json file does not exist.');
  });

  let plus;
  if (command === 'enroll-plus') {
    const sourcePath = await realpath(value).catch(() => { throw new SafeError('The Plus auth file does not exist.'); });
    if (sourcePath === authPath) throw new SafeError('Use an isolated Pi agent directory for the Plus login.');
    plus = await readFile(sourcePath, 'utf8').then(json => JSON.parse(json).openai).catch(() => {
      throw new SafeError('Cannot read the temporary Plus auth file.');
    });
    if (!isOAuth(plus)) throw new SafeError('The temporary file has no native ChatGPT OAuth login.');
  }

  const result = await new FileAuthStorageBackend(authPath).withLockAsync(text => {
    const auth = JSON.parse((text ?? '').replace(/^\uFEFF/, ''));
    const currentCredential = auth?.openai;
    if (!isOAuth(currentCredential)) throw new SafeError('The active OpenAI entry is not native ChatGPT OAuth.');
    const reserved = Object.keys(slots).filter(plan => Object.hasOwn(auth, slots[plan]));
    if (reserved.length > 1 || (reserved.length && !isOAuth(auth[slots[reserved[0]]]))) {
      throw new SafeError('The OpenAI standby entries are inconsistent. No changes made.');
    }
    if (command === 'status') {
      return { result: reserved.length ? `Active OpenAI account: ${other(reserved[0])}` : 'OpenAI is connected; Plus is not enrolled.' };
    }
    if (command === 'enroll-plus') {
      if (reserved.length) throw new SafeError('Both OpenAI accounts are already enrolled.');
      if (sameAccount(currentCredential, plus)) throw new SafeError('Sign in to a different ChatGPT account for Plus.');
      auth[slots.plus] = plus;
      return { result: 'Plus enrolled. Active OpenAI account: pro', next: JSON.stringify(auth, null, 2) };
    }
    if (!reserved.length) throw new SafeError('Enroll the Plus account first.');
    const standby = reserved[0];
    const active = other(standby);
    if (active === value) return { result: `Active OpenAI account: ${active}` };
    if (sameAccount(currentCredential, auth[slots[standby]])) throw new SafeError('Active and standby credentials match. No changes made.');
    // One slot per account. Native OAuth refresh uses this same lock and the openai slot.
    auth.openai = auth[slots[standby]];
    auth[slots[active]] = currentCredential;
    delete auth[slots[standby]];
    return { result: `Active OpenAI account: ${value}`, next: JSON.stringify(auth, null, 2) };
  });
  console.log(result);
}

class SafeError extends Error {}

main(process.argv.slice(2)).catch(error => {
  console.error(error instanceof SafeError ? error.message : 'OpenAI account change failed; check the Pi runtime and auth store.');
  process.exitCode = 1;
});
