// One projection of native Pi JSON events for the owner and project chat renderer.
import type { createChatImages } from './chat-images.ts';

function resultText(result: any): string {
  if (!result) return '';
  if (typeof result === 'string') return result;
  const parts = Array.isArray(result.content) ? result.content : [];
  const text = parts.filter(p => p?.type === 'text').map(p => String(p.text || '')).filter(Boolean).join('\n');
  if (text) return text;
  if (parts.some(p => p?.type === 'image')) return '[Image result]';
  try { return JSON.stringify(result); } catch { return ''; }
}

export function projectPiEvents(images: ReturnType<typeof createChatImages>, onProgress?, onStage?, onTools?) {
  const sections = [''];
  const tools: any[] = [];
  const answer = () => sections.at(-1)!;
  let thinking = '', thinkingSegment = 0;
  const stage = () => onStage?.({ stage: 'thinking', thinking, thinkingSegment });
  const toolEntry = ev => ({ id: ev.toolCallId || ('t' + tools.length), name: ev.toolName || 'tool',
    args: ev.args || null, output: '', isError: false, running: true, startedAt: Date.now() });
  return { sections, tools, accept(ev: any) {
    if (ev.type === 'message_update') {
      const part = ev.assistantMessageEvent;
      if (part?.type === 'text_delta') {
        sections[sections.length - 1] += part.delta;
        let entry = tools.at(-1);
        if (entry?.kind !== 'text') tools.push(entry = { id: 'text-' + tools.length, kind: 'text', text: '' });
        entry.text += part.delta; onTools?.(tools); onProgress?.(answer());
      } else if (part?.type === 'thinking_delta') {
        thinking += part.delta || ''; stage();
      } else if (part?.type === 'thinking_start') {
        if (answer().trim()) sections.push('');
        thinking = ''; thinkingSegment++; stage(); onProgress?.(answer());
      }
    } else if (ev.type === 'tool_execution_start') {
      tools.push(toolEntry(ev)); onTools?.(tools); stage(); onProgress?.(answer());
    } else if (ev.type === 'tool_execution_update') {
      const item = tools.find(t => t.id === ev.toolCallId);
      if (item) {
        const text = resultText(ev.partialResult);
        if (text) item.output = text;
        onTools?.(tools);
      }
    } else if (ev.type === 'tool_execution_end') {
      let item = tools.find(t => t.id === ev.toolCallId);
      if (!item) tools.push(item = toolEntry(ev));
      const text = resultText(ev.result);
      if (text) item.output = text;
      item.images = images.fromResult(ev.result);
      if (ev.result?.content?.some(p => p?.type === 'image') && !item.images.length) item.output += '\n[Image preview could not be stored.]';
      item.isError = ev.isError === true; item.running = false; item.durationMs = ev.durationMs;
      onTools?.(tools); stage();
    }
  } };
}
