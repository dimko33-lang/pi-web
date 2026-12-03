import './legacy-compat.ts';
import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';
import { readFileSync, writeSync } from 'node:fs';

/** Private turn instructions and FD 3 telemetry stay separate from chat output. */
export default function (pi: ExtensionAPI) {
  if (process.env.PI_WEB_CONTEXT_FD !== '3') return;
  const systemFile = process.env.PI_WEB_PROFILE_PROMPT;
  if (systemFile) {
    const text = readFileSync(systemFile, 'utf8');
    pi.on('before_agent_start', event => { event.systemPromptOptions.forceSystemPrompt = text; });
  }
  const limit = Number(process.env.PI_WEB_MEMORY_LIMIT);
  if (limit === 100 || limit === 200) {
    pi.on('context', event => {
      // Cut at a user boundary, never between a tool call and its results.
      let earlier = 0;
      for (let i = event.messages.length - 1; i >= 0; i--) {
        const message = event.messages[i];
        if (message.role === 'user' || (message.role === 'assistant' && message.content.some(part => part.type === 'text'))) earlier++;
        if (earlier > limit + 1) {
          const first = event.messages.findIndex((entry, pos) => pos > i && entry.role === 'user');
          if (first > 0) return { messages: event.messages.slice(first) };
          break;
        }
      }
    });
  }
  let last = '';
  const publish = (_event: unknown, ctx: ExtensionContext) => {
    try {
      const data = JSON.stringify({
        type: 'context_usage',
        session: ctx.sessionManager.getSessionId(),
        model: ctx.model ? ctx.model.provider + '/' + ctx.model.id : null,
        usage: ctx.getContextUsage() ?? null
      });
      if (data !== last) { writeSync(3, data + '\n'); last = data; }
    } catch { /* Telemetry failure must not affect agent execution. */ }
  };
  pi.on('session_start', publish);
  pi.on('model_select', publish);
  pi.on('agent_start', publish);
  pi.on('message_end', publish);
  pi.on('turn_start', publish);
  pi.on('turn_end', publish);
  pi.on('session_compact', publish);
  pi.on('session_tree', publish);
  pi.on('agent_settled', publish);
  pi.on('session_shutdown', publish);
}
