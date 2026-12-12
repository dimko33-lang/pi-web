import './legacy-compat.ts';
/* CHAT MODEL CATALOG: direct OpenAI, DeepSeek and Moonshot providers.
   Selection persists in data/model.txt without changing the Pi session.
   Prices are catalog estimates in USD per million tokens, not live quotes. */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

export type ModelInfo = {
  id: string;
  label: string;
  hint: string;
  tier: 'fast' | 'good' | 'top' | 'max';
  inUsd: number;
  outUsd: number;
  /** Billing provider. */
  provider: 'openai' | 'deepseek' | 'moonshot';
  /** Supports image input and generic tool screenshots. */
  vision?: boolean;
};

export const PAID_ASTRA = 'openai-key/gpt-6.3-astra';

export const MODELS: ModelInfo[] = [
  /* Premium tier. */
  {
    id: 'openai/gpt-5.5-pro',
    label: 'GPT-5.5 Pro',
    hint: 'OpenAI flagship in pro mode for complex mathematics and large refactors',
    tier: 'max', inUsd: 30.00, provider: 'openai', outUsd: 180.00, vision: true
  },
  {
    id: 'openai/gpt-5.4-pro',
    label: 'GPT-5.4 Pro',
    hint: 'Previous flagship in pro mode, priced like 5.5 Pro',
    tier: 'max', inUsd: 30.00, provider: 'openai', outUsd: 180.00, vision: true
  },
  {
    id: 'openai/gpt-5.2-pro',
    label: 'GPT-5.2 Pro',
    hint: 'Earlier flagship in pro mode, slightly cheaper than 5.4 Pro',
    tier: 'max', inUsd: 21.00, provider: 'openai', outUsd: 168.00, vision: true
  },
  {
    id: 'openai/gpt-5-pro',
    label: 'GPT-5 Pro',
    hint: 'First generation-5 pro model; expensive and thorough',
    tier: 'max', inUsd: 15.00, provider: 'openai', outUsd: 120.00, vision: true
  },
  {
    id: 'openai/gpt-6-astra',
    label: 'GPT-6 Astra',
    hint: 'Powerful flagship; reserve for tasks that Sol cannot handle',
    tier: 'max', inUsd: 10.00, provider: 'openai', outUsd: 50.00, vision: true
  },
  {
    id: 'openai/gpt-6.3-astra',
    label: 'GPT-6.3 Astra',
    hint: 'OpenAI flagship for complex coding, visual design and research',
    tier: 'max', inUsd: 8.00, provider: 'openai', outUsd: 40.00, vision: true
  },
  {
    id: PAID_ASTRA,
    label: 'GPT-6.3 Astra Key',
    hint: 'Paid OpenAI API · native audio',
    tier: 'max', inUsd: 8.00, provider: 'openai', outUsd: 40.00, vision: true
  },
  {
    id: 'openai/gpt-6.2-astra',
    label: 'GPT-6.2 Astra',
    hint: 'Newer Astra: stronger science and documents, 20% cheaper than Astra 6',
    tier: 'max', inUsd: 8.00, provider: 'openai', outUsd: 40.00, vision: true
  },
  {
    id: 'openai/chat-latest',
    label: 'GPT Chat Latest',
    hint: 'Latest OpenAI chat model; premium option for important conversations',
    tier: 'max', inUsd: 5.00, provider: 'openai', outUsd: 30.00, vision: true
  },
  {
    id: 'openai/gpt-5.5',
    label: 'GPT-5.5',
    hint: 'Previous general-purpose flagship for work on large files',
    tier: 'top', inUsd: 5.00, provider: 'openai', outUsd: 30.00, vision: true
  },

  /* Higher-priced tier. */
  {
    id: 'openai/gpt-5.6-sol',
    label: 'GPT-5.6 Sol',
    hint: 'Strong coding and agent-task model',
    tier: 'top', inUsd: 4.00, provider: 'openai', outUsd: 20.00, vision: true
  },
  {
    id: 'openai/gpt-5.4',
    label: 'GPT-5.4',
    hint: 'Reliable general-purpose model for long sessions',
    tier: 'top', inUsd: 2.50, provider: 'openai', outUsd: 15.00, vision: true
  },
  {
    id: 'openai/gpt-5.2',
    label: 'GPT-5.2',
    hint: 'Previous flagship with strong general capabilities',
    tier: 'top', inUsd: 1.75, provider: 'openai', outUsd: 14.00, vision: true
  },
  {
    id: 'openai/gpt-5.3-codex',
    label: 'GPT-5.3 Codex',
    hint: 'Code-specialized model for programming tasks',
    tier: 'top', inUsd: 1.75, provider: 'openai', outUsd: 14.00, vision: true
  },
  {
    id: 'openai/gpt-5.6-terra',
    label: 'GPT-5.6 Terra',
    hint: 'Capable and relatively affordable',
    tier: 'top', inUsd: 2.00, provider: 'openai', outUsd: 12.00, vision: true
  },
  {
    id: 'openai/gpt-4o',
    label: 'GPT-4o',
    hint: 'Established model with image support and broad availability',
    tier: 'good', inUsd: 2.50, provider: 'openai', outUsd: 10.00, vision: true
  },
  {
    id: 'openai/gpt-6-sol',
    label: 'GPT-6 Sol',
    hint: 'Generation-6 flagship balancing cost and capability',
    tier: 'top', inUsd: 2.00, provider: 'openai', outUsd: 10.00, vision: true
  },
  {
    id: 'openai/gpt-6.2-sol',
    label: 'GPT-6.2 Sol',
    hint: 'General-purpose reasoning and coding model',
    tier: 'top', inUsd: 2.00, provider: 'openai', outUsd: 10.00, vision: true
  },
  {
    id: 'openai/gpt-6.1-sol',
    label: 'GPT-6.1 Sol',
    hint: 'Recommended for UI work: CSS, buttons and panels; cheaper than Astra',
    tier: 'top', inUsd: 2.00, provider: 'openai', outUsd: 10.00, vision: true
  },
  {
    id: 'openai/gpt-5',
    label: 'GPT-5',
    hint: 'Generation-5 baseline; general-purpose and predictable',
    tier: 'good', inUsd: 1.25, provider: 'openai', outUsd: 10.00, vision: true
  },
  {
    id: 'openai/gpt-5.1',
    label: 'GPT-5.1',
    hint: 'More capable than GPT-5 at the same listed price',
    tier: 'good', inUsd: 1.25, provider: 'openai', outUsd: 10.00, vision: true
  },
  {
    id: 'openai/gpt-4.1',
    label: 'GPT-4.1',
    hint: 'Reliable non-reasoning model for fast responses',
    tier: 'good', inUsd: 2.00, provider: 'openai', outUsd: 8.00, vision: true
  },
  {
    id: 'openai/o3',
    label: 'o3',
    hint: 'OpenAI reasoning model for logic and mathematics',
    tier: 'good', inUsd: 2.00, provider: 'openai', outUsd: 8.00, vision: true
  },
  {
    id: 'moonshotai/kimi-k3.1-pro',
    label: 'Kimi K3.1 Pro',
    hint: 'Strong on long code inputs',
    tier: 'top', inUsd: 2.00, provider: 'moonshot', outUsd: 10.00
  },

  /* Midrange tier. */
  {
    id: 'openai/gpt-6.1-terra',
    label: 'GPT-6.1 Terra',
    hint: 'Everyday edits, code and writing at a lower cost than Astra',
    tier: 'good', inUsd: 1.00, provider: 'openai', outUsd: 5.00, vision: true
  },
  {
    id: 'openai/gpt-5.4-mini',
    label: 'GPT-5.4 mini',
    hint: 'Fast, low-cost model for simple tasks',
    tier: 'good', inUsd: 0.75, provider: 'openai', outUsd: 4.50, vision: true
  },
  {
    id: 'openai/gpt-5-mini',
    label: 'GPT-5 mini',
    hint: 'Small edits and short answers',
    tier: 'fast', inUsd: 0.25, provider: 'openai', outUsd: 2.00, vision: true
  },
  {
    id: 'openai/gpt-4.1-mini',
    label: 'GPT-4.1 mini',
    hint: 'Low-cost non-reasoning model for immediate responses',
    tier: 'fast', inUsd: 0.40, provider: 'openai', outUsd: 1.60, vision: true
  },
  {
    id: 'deepseek/deepseek-v4-pro',
    label: 'DeepSeek V4 Pro',
    hint: 'Capable, low-cost general-purpose model',
    tier: 'good', inUsd: 1.32, provider: 'deepseek', outUsd: 3.96
  },
  {
    id: 'moonshotai/kimi-k2.7-code',
    label: 'Kimi K2.7 Code',
    hint: 'Code-focused model with a listed 262k context window',
    tier: 'good', inUsd: 0.67, provider: 'moonshot', outUsd: 3.35
  },
  {
    id: 'moonshotai/kimi-k3',
    label: 'Kimi K3',
    hint: 'Very low input cost with premium output pricing',
    tier: 'good', inUsd: 0.17, provider: 'moonshot', outUsd: 20.00
  },

  /* Budget tier. */
  {
    id: 'openai/gpt-5.4-nano',
    label: 'GPT-5.4 nano',
    hint: 'Low-cost reasoning model for drafts and small tasks',
    tier: 'fast', inUsd: 0.20, provider: 'openai', outUsd: 1.25, vision: true
  },
  {
    id: 'openai/gpt-4o-mini',
    label: 'GPT-4o mini',
    hint: 'Established low-cost model with image support',
    tier: 'fast', inUsd: 0.15, provider: 'openai', outUsd: 0.60, vision: true
  },
  {
    id: 'openai/gpt-5-nano',
    label: 'GPT-5 nano',
    hint: 'Minimal cost for simple answers',
    tier: 'fast', inUsd: 0.05, provider: 'openai', outUsd: 0.40, vision: true
  },
  {
    id: 'openai/gpt-6-luna',
    label: 'GPT-6 Luna',
    hint: 'Low-cost option for straightforward edits',
    tier: 'fast', inUsd: 0.10, provider: 'openai', outUsd: 0.50, vision: true
  },
  {
    id: 'deepseek/deepseek-flash',
    label: 'DeepSeek Flash',
    hint: 'Budget model with low cached-input pricing for long conversations',
    tier: 'fast', inUsd: 0.30, provider: 'deepseek', outUsd: 1.20, vision: true
  },
];

// Explicit project catalog, independent of other browser applications.
const enabledModelIds: string[] = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'models.json'), 'utf8'));

export const DEFAULT_MODEL = process.env.PI_WEB_MODEL
  || 'openai/gpt-6.1-sol';

/* MODEL SELECTION: persist a catalog-valid model ID in data/model.txt. */
const STORE = path.join(__dirname, '..', 'data', 'browser-model.txt');

export function loadSaved(file = STORE): string {
  try {
    const id = fs.readFileSync(file, 'utf8').trim();
    if (id && enabledModelIds.includes(id) && MODELS.some((m) => m.id === id)) return id;
  } catch { /* Fall back to the default if the selection file is unreadable. */ }
  return DEFAULT_MODEL;
}

function saveSaved(id: string) {
  try {
    fs.mkdirSync(path.dirname(STORE), { recursive: true });
    fs.writeFileSync(STORE, id);
  } catch { /* Selection persistence is best-effort. */ }
}

let current = loadSaved();

/* The displayed selection is also the model used for execution. */
export function getModel() {
  return current;
}

export function setModel(id: string): string {
  const hit = MODELS.find((m) => m.id === id);
  // Accept catalog IDs only, never arbitrary client-supplied model names.
  if (!hit || !enabledModelIds.includes(id)) throw new Error('unknown model: ' + id);
  current = hit.id;
  saveSaved(current);
  return current;
}

export function resetModel() {
  current = DEFAULT_MODEL;
  saveSaved(current);
}


// Only metadata crosses into the panel. Do not cache a provider credential or write owner auth.
type AuthMenu = {types: Record<string, 'oauth'|'api_key'|null>, openaiChat: string[]};
const run = promisify(execFile);
export async function terminalCatalog():Promise<AuthMenu>{
  const {stdout}=await run('/usr/bin/python3',['-I','/usr/local/lib/pi-owner-auth/client.py','catalog'],{timeout:6000,maxBuffer:65536});
  return JSON.parse(stdout);
}
function compatible(id:string, a:AuthMenu){
  return !id.startsWith('openai/') || a.types.openai!=='oauth' || a.openaiChat.includes(id.slice(7));
}
export async function verifyTerminalModel(id:string, forTurn:boolean){
  const provider=id.split('/')[0];if(!['openai','openai-key','deepseek'].includes(provider))return;
  const a=await terminalCatalog().catch(()=>{throw Error('Terminal Pi authorization status unavailable.');});
  if(id===PAID_ASTRA && forTurn && a.types[provider]!=='api_key')throw Error('GPT-6.3 Astra Key: no separate paid OpenAI API key configured. No authorization fallback.');
  if(forTurn && !a.types[provider])throw Error('Not connected: run pi on the server and use /login for '+provider+'.');
  if(!compatible(id,a))throw Error('Not in the local Pi subscription chat catalog: '+id);
}
export function availableModels(a:AuthMenu|null):ModelInfo[]{
  return MODELS.filter(m=>enabledModelIds.includes(m.id)&&(!a||compatible(m.id,a))).map(m=>{
    if(m.id===PAID_ASTRA) return {...m,hint:m.hint+(a?.types['openai-key']==='api_key'?' · key configured':' · key not configured')};
    if(!['openai','deepseek'].includes(m.provider))return m;
    const kind=a?.types[m.provider];const label=!a?'Authorization status unavailable':kind==='oauth'?'Terminal Pi: subscription':kind==='api_key'?'Terminal Pi: API key':'Terminal Pi: not connected';
    return {...m,hint:m.hint+' · '+label};
  }).sort((a,b)=>(b.inUsd+b.outUsd)-(a.inUsd+a.outUsd));
}
