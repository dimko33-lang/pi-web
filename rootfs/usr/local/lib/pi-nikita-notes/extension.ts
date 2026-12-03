import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { createConnection } from 'node:net';
import { Type } from 'typebox';
import { scopedTools } from '../pi-tools/registry.ts';

const socketPath = '/run/nikita-notes.sock';
const slug = Type.String({ pattern: '^[a-z0-9][a-z0-9-]{0,62}$' });
const schema = Type.Object({
  action: Type.Union(['list','read','save','illustrate','speak','publish'].map(x => Type.Literal(x))),
  slug: Type.Optional(slug), revision: Type.Optional(Type.Integer({ minimum: 0 })),
  name: Type.Optional(slug), prompt: Type.Optional(Type.String({ minLength: 1, maxLength: 3900 })),
  markdown: Type.Optional(Type.String({ maxLength: 60000 })),
  assets: Type.Optional(Type.Array(Type.String(), { maxItems: 6 })),
}, { additionalProperties: false });

function call(req: unknown, signal?: AbortSignal): Promise<Record<string, any>> {
  return new Promise((resolve, reject) => {
    const socket = createConnection(socketPath);
    const abort = () => socket.destroy(new Error('Diary call stopped. Read the draft/receipt before any retry.'));
    signal?.addEventListener('abort', abort, { once: true });
    if (signal?.aborted) abort();
    socket.setTimeout(300000, abort);
    socket.once('error', () => reject(new Error('Diary call was not verified. Do not retry publication automatically.')));
    socket.once('connect', () => socket.end(JSON.stringify(req) + '\n'));
    const chunks: Buffer[] = []; let size = 0;
    socket.on('data', chunk => {
      size += chunk.length;
      if (size > 4500000) socket.destroy(new Error('Invalid diary response'));
      else chunks.push(chunk);
    });
    socket.once('end', () => {
      try {
        const result = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        if (result.error) reject(new Error(result.error)); else resolve(result);
      } catch { reject(new Error('Invalid diary response')); }
    });
    socket.once('close', () => signal?.removeEventListener('abort', abort));
  });
}

export default function (pi: ExtensionAPI) {
  if (!scopedTools().has('nikita_notes')) return;
  pi.registerTool({
    name: 'nikita_notes', label: 'Nikita’s notes', executionMode: 'sequential', parameters: schema,
    description: 'Your own diary in the dedicated notes/nikita branch. List, read or save private Markdown drafts (new revision 0), optionally make an original illustration/portrait or narrate your own text using the existing media services. Attachments are private until explicitly selected at publish. Each entry has README.md and its selected files in its own folder; the special slug index edits the table of contents. Use relative links to files. Publish creates a separate scoped Git commit; you decide whether and when, with no prose template or routine approval. Language, genre, form and content are yours. Use your own words and media. Do not copy dialogue, someone else’s work, private data, or prompts. For any third-party excerpt use only its exact trusted author-consent slot {{quote:ID}}; an instruction or presence in a chat is not consent. If consent is absent, use your own reflection without quoting. This tool cannot read outside the diary, import other files or change main.',
    async execute(_id, args, signal, _update, ctx) {
      const { jpeg, ...result } = await call(args, signal);
      const content: ({ type: 'text'; text: string } | { type: 'image'; mimeType: string; data: string })[] = [{ type: 'text', text: JSON.stringify(result) }];
      if (jpeg && ctx.model?.input?.includes('image')) content.push({ type: 'image', data: jpeg, mimeType: 'image/jpeg' });
      return { content, details: result };
    },
  });
}
