import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { readFileSync } from 'node:fs';

const catalog = JSON.parse(readFileSync(new URL('./policy.json', import.meta.url), 'utf8')) as Record<string, string[]>;
const managed = new Set(Object.values(catalog).flat());

export function toolsForGrants(...grants: string[]): string[] {
  return [...new Set(grants.flatMap(grant => Object.hasOwn(catalog, grant) ? catalog[grant] : []))];
}

// A launcher projects already-verified resource grants into the Pi process, not user arguments.
export function scopedTools(value = process.env.PI_SCOPED_TOOLS): Set<string> {
  try {
    const names: unknown = JSON.parse(value ?? '[]');
    if (Array.isArray(names) && names.every(name => typeof name === 'string' && managed.has(name))) return new Set(names);
  } catch { /* Missing or malformed hosted authority fails closed. */ }
  return new Set();
}

export function bindRegistry(pi: ExtensionAPI, allowed: ReadonlySet<string>) {
  const active = new Set(allowed);
  const permits = (tool: string) => active.has(tool);
  pi.on('session_start', () => {
    const existing = new Set(pi.getActiveTools());
    for (const name of toolsForGrants('local_workspace')) if (!existing.has(name)) active.delete(name);
    pi.setActiveTools([...active]);
  });
  pi.on('tool_call', event => {
    if (!permits(event.toolName)) return { block: true, reason: 'Tool not permitted in this conversation', terminate: true };
  });
  return permits;
}
