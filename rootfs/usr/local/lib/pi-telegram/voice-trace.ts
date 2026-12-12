// Temporary wire receipt. Do not retain or print voice text, payloads, or digests.
import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { createHash } from 'node:crypto';

const prefixes = {
  current: '[Новое голосовое сообщение пользователя, распознано автоматически]:\n',
  quoted: '[Quoted audio transcript, context only]:\n',
  error: '[Speech not transcribed: ',
} as const;
type Receipt = {source:number; audio:number; kind:keyof typeof prefixes; length:number; digest:string};

export function installRoomAsrTrace(pi: ExtensionAPI) {
  const raw = process.env.PI_ROOM_ASR_RECEIPTS;
  if (!raw) return;
  delete process.env.PI_ROOM_ASR_RECEIPTS;
  let receipts: Receipt[];
  try { receipts = JSON.parse(raw); } catch { return; }
  if (!Array.isArray(receipts) || !receipts.length || receipts.length > 2 || receipts.some(r => !r ||
    !Number.isSafeInteger(r.source) || r.source <= 0 || !Number.isSafeInteger(r.audio) || r.audio <= 0 ||
    !Object.hasOwn(prefixes,r.kind) || !Number.isSafeInteger(r.length) || r.length <= 0 || r.length > 480256 ||
    typeof r.digest !== 'string' || !/^[0-9a-f]{64}$/.test(r.digest))) return;
  let checked = false;
  pi.on('before_provider_request', event => {
    if (checked) return;
    checked = true;
    const found = new Set<Receipt>();
    const walk = (value: unknown, depth = 0) => {
      if (depth > 20 || found.size === receipts.length) return;
      if (typeof value === 'string') {
        for (const r of receipts) {
          if (found.has(r)) continue;
          const prefix = prefixes[r.kind];
          for (let i = value.indexOf(prefix); i >= 0; i = value.indexOf(prefix, i + prefix.length)) {
            // Avoid encoding large image strings or unrelated parts of the prompt.
            const bytes = Buffer.from(value.slice(i, i + r.length)).subarray(0, r.length);
            if (bytes.length === r.length && createHash('sha256').update(bytes).digest('hex') === r.digest) {
              found.add(r); break;
            }
          }
        }
      } else if (value && typeof value === 'object') {
        for (const v of Object.values(value)) walk(v, depth+1);
      }
    };
    try {
      walk(event.payload);
      for (const r of receipts) process.stderr.write(`\nRoom ASR wire source_id=${r.source} audio_id=${r.audio} kind=${r.kind} present=${Number(found.has(r))}\n`);
    } catch { /* Diagnostics never modify or block a request. */ }
  });
}
