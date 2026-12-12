import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { spawnSync } from 'node:child_process';
import { closeSync, constants, fstatSync, openSync, readFileSync } from 'node:fs';

export const PAID_ASTRA = 'openai-key/gpt-6.3-astra';
// OpenAI Responses limits for inline input_audio, including the data URL prefix.
const INLINE_LIMIT = 50 * 1024 ** 2;
const MAX_SECONDS = 20 * 60;
const probe = '/usr/local/lib/pi-telegram/engine/media-decoder/voice-pcm.cjs';
const mimes = { mp3: 'audio/mpeg', ogg: 'audio/ogg', wav: 'audio/wav' } as const;
export type AudioSource = { path: string; format: keyof typeof mimes };

type Rejection = 'inline' | 'duration' | 'unreadable';
type Attachment = { type: 'input_audio'; audio_url: string };

function readAudio(source: AudioSource): Attachment | Rejection {
  const fd = openSync(source.path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const st = fstatSync(fd);
    if (!st.isFile() || st.size < 1) return 'unreadable';
    const prefix = `data:${mimes[source.format]};base64,`;
    if (prefix.length + 4 * Math.ceil(st.size / 3) > INLINE_LIMIT) return 'inline';
    const r = spawnSync('/opt/node22/bin/node', ['--max-old-space-size=96','--wasm-max-mem-pages=4096',probe, source.format,'--probe'], {
      stdio: [fd, 'pipe', 'ignore'], encoding: 'utf8', maxBuffer: 1024, timeout: 8000,
      env: { PATH: '/usr/bin:/bin' },
    });
    if (r.status !== 0 || !r.stdout) return 'unreadable';
    const duration = JSON.parse(r.stdout).duration;
    if (typeof duration !== 'number' || !Number.isFinite(duration) || duration <= 0) return 'unreadable';
    if (duration > MAX_SECONDS) return 'duration';
    const bytes = readFileSync(fd);
    if (bytes.length !== st.size) return 'unreadable';
    return { type: 'input_audio', audio_url: prefix + bytes.toString('base64') };
  } finally { closeSync(fd); }
}

/** Only the authenticated, explicitly selected paid model can receive current-turn audio. */
export function installNativeAudio(pi: ExtensionAPI) {
  const setting = process.env.PI_TURN_NATIVE_AUDIO;
  delete process.env.PI_TURN_NATIVE_AUDIO; // Never pass a media reference into tools' environments.
  if (!setting) return;
  let source: AudioSource;
  try {
    source = JSON.parse(setting);
    if (typeof source.path !== 'string' || !source.path.startsWith('/') || !Object.hasOwn(mimes,source.format)) return;
  } catch { return; }
  let currentPrompt = '';
  let attachment: ReturnType<typeof readAudio> | undefined;
  pi.on('before_agent_start', event => { currentPrompt = event.prompt.trim(); });
  pi.on('before_provider_request', (event, ctx) => {
    if (!currentPrompt || ctx.model?.provider !== 'openai-key' || ctx.model.api !== 'openai-responses' || ctx.model.id !== 'gpt-6.3-astra') return;
    const payload = event.payload as { model?:string; input?: {role?:string; content?:{type:string; text?:string}[]}[] } | null;
    if (payload?.model !== ctx.model.id || !Array.isArray(payload.input)) return;
    const user = payload.input.findLast(item => item?.role === 'user');
    if (!Array.isArray(user?.content) || !user.content.some(p => p.type === 'input_text' && p.text?.includes(currentPrompt))) return;
    if (attachment === undefined) {
      try { attachment = readAudio(source); } catch { attachment = 'unreadable'; }
    }
    if (attachment === 'inline' || attachment === 'duration') {
      // Do not pay for a text-only answer to an over-limit clip. The caller displays this fixed reason.
      process.stderr.write(`\nNative audio rejected: ${attachment}\n`);
      ctx.abort();
      return;
    }
    const media = attachment === 'unreadable' ? {type:'input_text',text:'[Native audio was not attached: unreadable. Do not claim to have heard it.]'} : attachment;
    return { ...payload, input: payload.input.map(item => item === user ? {...item, content: [...user.content!,media]} : item) };
  });
}
