import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { execFile } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { constants } from 'node:fs';
import { open } from 'node:fs/promises';
import { basename, extname } from 'node:path';
import { Readable } from 'node:stream';
import { promisify } from 'node:util';

// Files API's documented 512 MB ceiling. The server remains authoritative.
const FILES_MAX = 512 * 1024 ** 2;
const FILES = 'https://api.openai.com/v1/files';
const fileIdPattern = /^file-[a-zA-Z0-9_-]+$/;
const videoMime = /^video\/[a-z0-9][a-z0-9.+-]{0,80}$/;
const extensions: Record<string, string> = {
  mp4: 'video/mp4', mov: 'video/quicktime', webm: 'video/webm', mkv: 'video/x-matroska',
  m4v: 'video/x-m4v', avi: 'video/x-msvideo', mpeg: 'video/mpeg', mpg: 'video/mpeg',
  ogv: 'video/ogg', '3gp': 'video/3gpp', '3g2': 'video/3gpp2',
  wmv: 'video/x-ms-wmv', flv: 'video/x-flv', mts: 'video/mp2t', m2ts: 'video/mp2t',
};
export type VideoSource = { path: string; mime: string; extension: string };

/** A type hint for the provider, not a local codec/container allowlist. */
export function nativeVideoSource(path: string, name: string, mimeHint: unknown): VideoSource | undefined {
  const mime = typeof mimeHint === 'string' ? mimeHint.toLowerCase().split(';')[0].trim() : '';
  const ext = extname(basename(name)).slice(1).toLowerCase();
  if (!videoMime.test(mime) && !Object.hasOwn(extensions,ext)) return;
  const type = videoMime.test(mime) ? mime : extensions[ext];
  const extension = /^[a-z0-9]{1,16}$/.test(ext) ? ext : Object.keys(extensions).find(k => extensions[k] === type) ?? '';
  return { path, mime: type, extension };
}

const messages = {
  size: 'OpenAI Files accepts at most 512 MB per file. The video was not shortened.',
  invalid: 'The original video could not be opened or read. No frame preview was substituted.',
  auth: 'OpenAI did not authorize video for Astra Key. Check the paid key and project permissions.',
  rate: 'OpenAI is rate-limiting video requests. The video was not shortened or substituted.',
  upload: 'OpenAI could not accept the original video upload. No frame preview was substituted.',
  read: 'OpenAI could not read the original video with video_read. The file was not shortened or replaced with a preview.',
  audio: 'OpenAI rejected the soundtrack: the request exceeds 64 MiB of decoded audio. The video was not shortened.',
  provider: 'OpenAI could not complete the request with the original video. No frame preview was substituted.',
} as const;
type Reason = keyof typeof messages;
class VideoError extends Error { constructor(readonly reason: Reason) { super(reason); } }
const marker = (reason: Reason) => process.stderr.write(`\nNative video rejected: ${reason}\n`);

type Receipt = { http?: number; request_id?: string };
type Fault = { error?: string; type?: string; code?: string; param?: string };
type Diagnostic = Receipt & Fault & {
  stage: 'files_upload' | 'responses' | 'video_read' | 'files_delete';
  result?: 'ok' | 'failed' | 'unobserved'; frames?: number; audio?: boolean;
};
const diagnosticPrefix = 'Native video diagnostic ';
const report = (record: Diagnostic) => process.stderr.write(`\n${diagnosticPrefix}${JSON.stringify(record)}\n`);
const requestId = (id: unknown) => typeof id === 'string' && /^req_[a-zA-Z0-9_-]{1,120}$/.test(id) ? id : undefined;
const statusCode = (code: unknown) => Number.isInteger(code) && Number(code) >= 100 && Number(code) <= 599 ? Number(code) : undefined;
const token = (field: unknown) => typeof field === 'string' && /^[a-zA-Z0-9_.\[\]-]{1,100}$/.test(field) ? field : undefined;

// Provider validation can echo invalid arguments. Keep the actual diagnostic, not prompts,
// credential strings, file references, URLs, or embedded media from the echoed payload.
function safeError(value: unknown, prompt = ''): string | undefined {
  if (typeof value !== 'string') return;
  let s = value.slice(0,8000);
  if (prompt) s = s.replaceAll(prompt,'[prompt]');
  return s.replace(/\b(?:data:|https?:\/\/)[^\s"'<>]+/gi,'[url]')
    .replace(/\bBearer\s+[^\s,;"']+/gi,'Bearer [redacted]')
    .replace(/\b(?:sk-[a-zA-Z0-9_-]{12,}|file-[a-zA-Z0-9_-]{5,})\b/g,'[redacted]')
    .replace(/(["'`])(?:\\.|(?!\1)[^\n\\])*\1/g,'[quoted value]')
    .replace(/\b[a-zA-Z0-9_+/=-]{64,}\b/g,'[redacted]')
    .replace(/[\x00-\x1f\x7f-\x9f\u2028\u2029]/g,' ').replace(/\s+/g,' ').trim().slice(0,420) || undefined;
}

function providerFault(value: unknown, prompt = ''): Fault {
  if (!value || typeof value !== 'object') return {error:safeError(value,prompt)};
  const entry = value as {type?:unknown;code?:unknown;param?:unknown;message?:unknown};
  return {type:token(entry.type),code:token(entry.code),param:token(entry.param),error:safeError(entry.message,prompt)};
}

function sdkFault(value: string, prompt = ''): Fault & Receipt {
  // The SDK exposes an HTTP error as a string, frequently with the structured body appended.
  const lead = /^(?:[\w -]+ API error \(([1-5]\d\d)\):|([1-5]\d\d)(?= |:))/.exec(value);
  const receipt = {http: statusCode(Number(lead?.[1] ?? lead?.[2])),
    request_id:requestId(/\brequest[ _-]?id\s*[:=]\s*(req_[a-zA-Z0-9_-]+)/i.exec(value)?.[1])};
  const brace = value.indexOf('{');
  if (brace >= 0) {
    try {
      const body = JSON.parse(value.slice(brace));
      const detail = providerFault(body?.error ?? body,prompt);
      if (detail.code || detail.error) return {...receipt,...detail};
    } catch { /* The Provider SDK also reports plain text and transport errors. */ }
  }
  return {...receipt,error:safeError(value,prompt)};
}

function localFault(err: unknown): Fault {
  if (!(err instanceof Error)) return {error:safeError(err)};
  const cause = err.cause as {code?:unknown;message?:unknown} | undefined;
  return {type:token(err.name),code:token(cause?.code),
    error:safeError(err.message + (typeof cause?.message === 'string' ? ': '+cause.message : ''))};
}

function httpReceipt(res: Response): Receipt {
  return {http:statusCode(res.status),request_id:requestId(res.headers.get('x-request-id'))};
}

export function nativeVideoDiagnostics(stderr: string): Diagnostic[] {
  const entries: Diagnostic[] = [];
  for (const line of stderr.split('\n')) {
    if (!line.startsWith(diagnosticPrefix) || line.length > 2000) continue;
    try {
      const d = JSON.parse(line.slice(diagnosticPrefix.length)) as Diagnostic;
      if (!['files_upload','responses','video_read','files_delete'].includes(d.stage)) continue;
      entries.push({stage:d.stage,http:statusCode(d.http),request_id:requestId(d.request_id),
        result:['ok','failed','unobserved'].includes(d.result ?? '') ? d.result : undefined,
        code:token(d.code),type:token(d.type),param:token(d.param),error:safeError(d.error),
        frames:Number.isSafeInteger(d.frames) && Number(d.frames)>=0 ? d.frames : undefined,
        audio:typeof d.audio==='boolean' ? d.audio : undefined});
    } catch { /* A partial stderr line is not a receipt. */ }
  }
  return entries;
}

export function nativeVideoHint(stderr: string, providerError = '', failed = false): string {
  const reason = /^Native video rejected: ([a-z]+)$/m.exec(stderr)?.[1];
  if (reason && Object.hasOwn(messages,reason)) return messages[reason as Reason];
  if (!failed) return '';
  const status = [...stderr.matchAll(/^Native video response status=(\d+)$/gm)].at(-1)?.[1] ??
    String(nativeVideoDiagnostics(stderr).findLast(d => d.stage === 'responses')?.http ?? '');
  const detail = providerError + '\n' + stderr;
  if (/\baudio_too_large\b|64\s*Mi?B[^\n]*decoded audio|decoded audio[^\n]*64\s*Mi?B/i.test(detail)) return messages.audio;
  if (status === '413') return messages.size;
  if (status === '401' || status === '403' || /no API key|authorization unavailable|invalid.api.key/i.test(detail)) return messages.auth;
  if (status === '429') return messages.rate;
  if (status === '400' || status === '422') return messages.read;
  return messages.provider;
}

async function brokerKey(signal?: AbortSignal): Promise<string> {
  try {
    const { stdout } = await promisify(execFile)('/usr/bin/python3', ['-I','/usr/local/lib/pi-owner-auth/client.py','openai-key'],
      { signal, timeout: 30000, maxBuffer: 16 * 1024, env: { PATH: '/usr/bin:/bin' } });
    const key = stdout.trim();
    if (!/^sk-[A-Za-z0-9_-]+$/.test(key)) throw Error();
    return key;
  } catch { throw new VideoError('auth'); }
}

type Transport = {
  request?: typeof fetch;
  credential?: (signal?: AbortSignal) => Promise<string>;
};

async function uploadVideo(source: VideoSource, request: typeof fetch, credential: NonNullable<Transport['credential']>,
                           signal?: AbortSignal, prompt = ''): Promise<{id:string; key:string}> {
  const fd = await open(source.path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)
    .catch(() => { throw new VideoError('invalid'); });
  let body: Readable | undefined;
  try {
    const stat = await fd.stat();
    if (!stat.isFile() || !stat.size) throw new VideoError('invalid');
    if (stat.size > FILES_MAX) throw new VideoError('size');
    const key = await credential(signal);
    const boundary = 'PiVideo' + randomUUID();
    const fields = [['purpose','user_data'],['expires_after[anchor]','created_at'],['expires_after[seconds]','3600']];
    const part = (name: string) => `--${boundary}\r\nContent-Disposition: form-data; name="${name}"`;
    const filename = 'clip' + (source.extension ? '.' + source.extension : '');
    const head = Buffer.from(fields.map(([k,v]) => `${part(k)}\r\n\r\n${v}\r\n`).join('') +
      `${part('file')}; filename="${filename}"\r\nContent-Type: ${source.mime}\r\n\r\n`);
    const tail = Buffer.from(`\r\n--${boundary}--\r\n`);
    body = Readable.from((async function* () {
      yield head;
      let sent = 0;
      for await (const chunk of fd.createReadStream({start:0,end:stat.size-1,autoClose:false})) {
        sent += chunk.length;
        yield chunk;
      }
      if (sent !== stat.size) throw new VideoError('invalid');
      yield tail;
    })());
    const init: RequestInit & {duplex:'half'} = {
      method:'POST', redirect:'error', signal, duplex:'half', body:body as unknown as BodyInit,
      headers:{authorization:`Bearer ${key}`,'content-type':`multipart/form-data; boundary=${boundary}`,
        'content-length':String(head.length+stat.size+tail.length)},
    };
    let res: Response;
    try { res = await request(FILES, init); }
    catch (error) {
      if (!signal?.aborted) report({stage:'files_upload',result:'failed',...localFault(error)});
      throw error;
    }
    const receipt = httpReceipt(res);
    const bodyData = await res.json().catch(() => ({})) as {id?:string;error?:{message?:string}};
    if (!res.ok) {
      const detail = bodyData;
      const status = res.status;
      report({stage:'files_upload',result:'failed',...receipt,...providerFault(detail.error,prompt)});
      if (status===413 || /file[^\n]*(?:too large|maximum size|512\s*Mi?B)/i.test(detail.error?.message ?? '')) throw new VideoError('size');
      if (status===401 || status===403) throw new VideoError('auth');
      if (status===429) throw new VideoError('rate');
      throw new VideoError('upload');
    }
    if (typeof bodyData.id !== 'string' || !fileIdPattern.test(bodyData.id)) {
      report({stage:'files_upload',result:'failed',...receipt,code:'missing_file_id'});
      throw new VideoError('upload');
    }
    report({stage:'files_upload',result:'ok',...receipt});
    return {id:bodyData.id,key};
  } finally {
    body?.destroy();
    await fd.close().catch(() => {});
  }
}

type Item = { type?: string; status?: string; execution?: string; output?: unknown; error?: unknown };
type TurnVideo = VideoSource & { quoted?: boolean };
type WireTool = { type?: string; execution?: string; environment?: {type?:string} };
type WireInput = { role?: string; type?: string; tools?: WireTool[]; content?: {type:string;text?:string}[] };
type UploadedVideo = { id:string; key:string };
const clientTools = new Set(['function','custom','namespace','computer','computer_use_preview','local_shell','apply_patch']);
const needsHandoff = (tool: WireTool) => tool.execution === 'client' || clientTools.has(tool.type ?? '') ||
  (tool.type === 'shell' && tool.environment?.type === 'local') ||
  (tool.type === 'tool_search' && tool.execution !== 'server');

/** The raw video and Files id never enter the Pi conversation or the tool environment. */
export function installNativeVideo(pi: ExtensionAPI, transport: Transport = {}) {
  const setting = process.env.PI_TURN_NATIVE_VIDEO;
  delete process.env.PI_TURN_NATIVE_VIDEO;
  if (!setting) return;
  let sources: TurnVideo[] | undefined;
  try {
    const value = JSON.parse(setting);
    const items = Array.isArray(value) ? value : [value]; // Pi Web passes a single source.
    if (items.length && items.every(v => v && typeof v.path === 'string' && v.path.startsWith('/') &&
        typeof v.mime === 'string' && (videoMime.test(v.mime) || v.mime === 'application/octet-stream') &&
        typeof v.extension === 'string' && /^(?:[a-z0-9]{1,16})?$/.test(v.extension))) sources = items;
  } catch { /* Fail closed at the paid provider boundary. */ }
  const request = transport.request ?? fetch;
  const credential = transport.credential ?? brokerKey;
  let currentPrompt = '', uploaded: Promise<UploadedVideo>[] | undefined;
  let sent = false, unreadable = false, read = false, audioTooLarge = false;
  let replyReceipt: Receipt = {}, modelFault: (Receipt & Fault) | undefined, readFault: Fault | undefined;
  let frames = 0, audio = false;
  let responseUrl = '', currentFileId = '';
  // The SDK can drop its response hook on failed HTTP requests. Observe only the
  // selected Responses call containing this turn's private Files reference, in this Pi process.
  const previousFetch = globalThis.fetch;
  const observedFetch: typeof fetch = async (input,init) => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    const watched = sent && currentFileId && url === responseUrl && init?.method?.toUpperCase() === 'POST' &&
      typeof init.body === 'string' && init.body.includes(JSON.stringify(currentFileId));
    if (!watched) return previousFetch(input,init);
    replyReceipt = {}; modelFault = undefined;
    try {
      const res = await previousFetch(input,init);
      replyReceipt = httpReceipt(res);
      return res;
    } catch (error) {
      modelFault = localFault(error);
      throw error;
    }
  };
  globalThis.fetch = observedFetch;
  const paid = (model: {provider?:string; api?:string; id?:string} | undefined) =>
    model?.provider === 'openai-key' && model.api === 'openai-responses' && model.id === 'gpt-6.3-astra';
  pi.on('before_agent_start', event => { currentPrompt = event.prompt.trim(); });
  pi.on('before_provider_request', async (event, ctx) => {
    if (!paid(ctx.model)) return;
    sent = false;
    const payload = event.payload as {model?:string;tools?:WireTool[];input?:WireInput[];tool_choice?:WireTool | string} | null;
    const user = Array.isArray(payload?.input) ? payload.input.findLast(item => item?.role === 'user') : undefined;
    if (!currentPrompt || !user?.content?.some(p => p.type === 'input_text' && p.text?.includes(currentPrompt))) return;
    try {
      if (!sources || payload?.model !== 'gpt-6.3-astra') throw new VideoError('invalid');
      const clips = sources;
      uploaded ??= clips.map(source => uploadVideo(source,request,credential,ctx.signal,currentPrompt));
      const files = await Promise.all(uploaded);
      // Hosted video cannot coexist with client tool handoffs. Filter declarations
      // only on this wire payload, without changing Pi's registry or past tool results.
      const tools = (payload.tools ?? []).filter(t => t.type !== 'video_read' && !needsHandoff(t));
      const choice = payload.tool_choice;
      const input = payload.input!.flatMap(item => {
        if (item === user) return [{...user,content:[...user.content!,
          ...files.flatMap(({id},index) => [
            {type:'input_text',text:clips[index].quoted ? 'Original video from the same-chat reply target:' : 'Original video attached to the current message:'},
            {type:'input_video_reference',execution:'server',file_id:id},
          ]),
          {type:'input_text',text:'Use video_read to inspect relevant frames and available original audio. If the read fails, report that instead of guessing.'},
        ]}];
        if (item.type !== 'additional_tools') return [item];
        const compatible = (item.tools ?? []).filter(t => !needsHandoff(t));
        return compatible.length ? [{...item,tools:compatible}] : [];
      });
      currentFileId = files[0].id;
      responseUrl = `${ctx.model!.baseUrl.replace(/\/$/,'')}/responses`;
      sent = true;
      process.stderr.write('\nNative video attached\n');
      return { ...payload, store:false, input, tools:[...tools,{type:'video_read',execution:'server'}],
        ...(choice && typeof choice === 'object' && needsHandoff(choice) ? {tool_choice:'auto'} : {}) };
    } catch (error) {
      if (!ctx.signal?.aborted) marker(error instanceof VideoError ? error.reason : 'upload');
      ctx.abort(); // Do not pay for a text-only answer to an attachment we did not send.
    }
  });
  pi.on('after_provider_response', (event,ctx) => {
    if (!sent || !paid(ctx.model)) return;
    replyReceipt = {http:statusCode(event.status) ?? replyReceipt.http,
      request_id:requestId(event.headers?.['x-request-id']) ?? replyReceipt.request_id};
    process.stderr.write(`\nNative video response status=${event.status}\n`);
  });
  pi.on('provider_stream_event', (event,ctx) => {
    if (!sent || !paid(ctx.model)) return;
    const data = event.data as {type?:string; item?:Item; response?:{output?:Item[];error?:unknown};code?:string;error?:unknown} | null;
    const items = data?.type === 'response.output_item.done' ? [data.item] :
      (Array.isArray(data?.response?.output) ? data.response.output : []);
    const error = data?.response?.error ?? (data?.type === 'error' ? data.error ?? data : undefined);
    if (error) {
      modelFault = providerFault(error,currentPrompt);
      if (modelFault.code === 'audio_too_large') audioTooLarge = true;
    }
    for (const item of items) {
      if (item?.type !== 'video_read_call_output' || item.execution !== 'server') continue;
      if (typeof item.output === 'string' || item.status === 'failed') {
        unreadable = true;
        readFault = providerFault(item.error ?? item.output,currentPrompt);
      } else if (item.output && typeof item.output === 'object') {
        read = true;
        const result = item.output as {frames?:unknown;audio?:unknown};
        frames = Math.max(frames,Array.isArray(result.frames)?result.frames.length:0);
        audio ||= Boolean(result.audio);
      }
    }
  });
  pi.on('message_end', (event,ctx) => {
    if (!sent || !paid(ctx.model) || event.message.role !== 'assistant') return;
    if (event.message.stopReason !== 'error' && event.message.stopReason !== 'aborted') return;
    const value = typeof event.message.errorMessage === 'string' ? event.message.errorMessage : event.message.stopReason;
    const detail = sdkFault(value,currentPrompt);
    modelFault = {...detail,...modelFault};
  });
  const cleanup = async () => {
    const pending = uploaded; uploaded = undefined;
    if (!pending) return;
    await Promise.all(pending.map(async upload => {
      const file = await upload.catch(() => undefined);
      if (!file) return;
      try {
        const res = await request(`${FILES}/${file.id}`, {method:'DELETE',redirect:'error',
          headers:{authorization:`Bearer ${file.key}`},signal:AbortSignal.timeout(10000)});
        const result = await res.json().catch(() => ({})) as {deleted?:boolean;error?:unknown};
        const gone = (res.ok && result.deleted === true) || res.status === 404;
        report({stage:'files_delete',result:gone?'ok':'failed',...httpReceipt(res),...(!gone?providerFault(result.error):{})});
        if (gone) return;
      } catch (error) {
        report({stage:'files_delete',result:'failed',...localFault(error)});
      }
      process.stderr.write('\nNative video cleanup deferred to file expiry\n');
    }));
  };
  pi.on('agent_settled', async () => {
    if (sent) {
      const result = modelFault || (replyReceipt.http && replyReceipt.http >= 400) ? 'failed' : replyReceipt.http ? 'ok' : 'unobserved';
      const receipt = {http:replyReceipt.http ?? modelFault?.http,request_id:replyReceipt.request_id ?? modelFault?.request_id};
      report({stage:'responses',result,...modelFault,...receipt});
      report({stage:'video_read',result:read?'ok':unreadable?'failed':'unobserved',...receipt,
        ...(readFault ?? {}),...(read ? {frames,audio} : {})});
    }
    if (audioTooLarge && !read) marker('audio');
    else if (unreadable && !read) marker('read');
    await cleanup();
  });
  pi.on('session_shutdown', async () => {
    if (globalThis.fetch === observedFetch) globalThis.fetch = previousFetch;
    await cleanup();
  });
}
