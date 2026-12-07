import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import net from 'node:net';
import { Router } from 'express';

export type Profile = {
  root?: boolean;
  textOutput?: boolean; voiceOutput?: boolean; voicePreset?: 'gacrux' | 'charon-elder';
  model: string; thinking: string; systemPrompt: boolean; character: string;
  customPrompt: string; customOn?: boolean; basePrompt?: string; baseOn?: boolean; piOn?: boolean; toolsOn?: boolean; tail: string; tailOn: boolean; memory: boolean;
  personLimit?: number; memoryLimit: number; backgroundLimit: number; replyMode: string;
  personOn?: boolean; groupOn?: boolean; backgroundOn?: boolean;
  memoryEpoch: string; memoryResetAt: number;
};
type CatalogEntry = {
  id: string; label: string; chatId: number | null; chatIds?: number[];
  kind?: 'group' | 'private' | 'private_default' | 'web'; tailKey: string;
  backgroundLimit?: number; enabledKey?: string; development?: boolean;
};
const windows = [['personOn', 'personLimit'], ['groupOn', 'memoryLimit'], ['backgroundOn', 'backgroundLimit']] as const;
function panelSettings(settings: Profile, entry: CatalogEntry) {
  if (!entry.kind || entry.kind === 'group') {
    // Project old groups into the new UI without writing the store or losing paused counts.
    for (const [on, count] of windows) settings[on] ??= settings.memory && (settings[count] ?? 0) > 0;
  }
  if (entry.kind === 'private') settings.voicePreset ??= 'gacrux';
  return settings;
}
// Keep the former tag-only value readable without silently widening old settings.
const modes = ['mention_reply', 'addressed', 'mentions', 'all', 'off'];
const roomText = {character:8000, customPrompt:20000, basePrompt:30000, tail:4000};
const roomFlags = ['systemPrompt','customOn','baseOn','tailOn','memory','personOn','groupOn','backgroundOn'];
const roomFields = [...Object.keys(roomText), ...roomFlags, ...windows.map(([, count]) => count), 'replyMode'];
type RoomGrant = { socket: string; peer: number; users: () => readonly number[]; link?: (actor:number, code:string) => unknown };
type RoomChange = { revision:number; actor:number; at:number; keys:string[]; before:Record<string,unknown>; after:Record<string,unknown>; undo?:number };
const plain = (v: any) => v && typeof v === 'object' && !Array.isArray(v);
const own = (v: any, keys: string[]) => Object.fromEntries(keys.map(k => [k, Object.hasOwn(v,k) ? v[k] : null]));

export class ProfileConflict extends Error {}

export function createConversationProfiles(options: {
  catalog: CatalogEntry[]; title: string; bound: boolean;
  directory: string; defaults: (entry: CatalogEntry) => Profile;
  basePrompt: () => string;
  models: () => string[]; thinking: (model: string) => Promise<{ levels: string[]; level: string }>;
  notice?: (entry: CatalogEntry) => string;
  room?: RoomGrant;
  ownerReceipt?: (ticket:string)=>Promise<object>; ownerSocket?:string;
  ownerWebSave?: (revision:number,patch:unknown)=>Promise<unknown>;
  file?: string;
  legacyWeb?: boolean;
  webCompatibility?: (legacy: object) => Record<string, unknown>;
  projectTasks?: { directory: string; owner: (req: any) => boolean };
  development?: { directory:string; account:string; identity:()=>number|null; owner:(req:any)=>boolean; provisioned?:(scope:string)=>boolean };
  webRoot?: { available: boolean; read: () => boolean };
  web?: { describe: () => any; thinking: (model: string) => Promise<{levels: string[]; level: string}>;
    save: (revision: number, patch: unknown) => Promise<unknown>;
    setRoot: (req: any, value: unknown) => void };
}) {
  const entries = (data: any): CatalogEntry[] => !options.bound ? options.catalog : [...options.catalog, ...(data.extra || [])].map(e => {
    const chatId = Object.hasOwn(data.bindings || {}, e.id) ? data.bindings[e.id] : e.chatId;
    return { ...e, chatId, chatIds: chatId ? [chatId] : [] };
  });
  const file = options.file || path.join(options.directory, 'conversation-profiles.json');
  const router = Router();
  const read = () => {
    try {
      const value = JSON.parse(fs.readFileSync(file, 'utf8'));
      if (options.legacyWeb && plain(value) && !Object.hasOwn(value, 'version')) {
        return { version: 1, revision: 0, profiles: {}, compatibility: options.webCompatibility?.(value) };
      }
      if (value.version !== 1 || !Number.isInteger(value.revision) || !value.profiles) throw Error('Invalid conversation profiles');
      return value;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error;
      return { version: 1, revision: 0, profiles: {} };
    }
  };
  const addressingNames = (): string[] | null => {
    try {
      const value = JSON.parse(fs.readFileSync(path.join(options.directory, 'addressing.json'), 'utf8'));
      if (!value || !Array.isArray(value.names) || value.names.length > 20
          || value.names.some((name: unknown) => typeof name !== 'string' || !name.trim() || name.length > 100)) return null;
      return value.names;
    } catch (error) {
      return (error as NodeJS.ErrnoException).code === 'ENOENT' ? [] : null;
    }
  };
  // Original, single-peer groups only. The Telegram worker can read, not write, this directory.
  const gateFile = (entry: CatalogEntry) => options.projectTasks && !options.bound &&
    ['piwep','curvelab'].includes(entry.id) && (!entry.kind || entry.kind === 'group') &&
    Number.isSafeInteger(entry.chatId) && entry.chatId! < 0 && (!entry.chatIds || entry.chatIds.every(id => id === entry.chatId))
    ? path.join(options.projectTasks.directory, 'task-gate.' + entry.id + '.' + entry.chatId) : null;
  function developmentFile(entry: CatalogEntry) {
    const d=options.development, peer=entry.chatId, accountId=d?.identity();
    // Only the deployment catalog enrolls a profile. A saved setting, label, or shared DM default never enrolls one.
    if (!d || (!d.provisioned && !options.catalog.some(e=>e.id===entry.id && e.development===true)) || !/^[a-z][a-z0-9_-]{0,79}$/.test(d.account)
        || !/^[a-z][a-z0-9_-]{0,79}$/.test(entry.id) || !Number.isSafeInteger(accountId) || !(accountId!>0)
        || !Number.isSafeInteger(peer) || !peer || (entry.kind==='private' ? peer<0 : (entry.kind && entry.kind!=='group') || peer>0)
        || entry.chatIds?.some(id=>id!==peer)) return null;
    const key=crypto.createHash('sha256').update(JSON.stringify(['telegram',d.account,accountId,entry.id,peer])).digest('hex');
    if(d.provisioned&&!d.provisioned('profile-'+key))return null;
    return path.join(d.directory,'develop.profile-'+key);
  }
  const gateOpen = (file: string) => {
    try { return /^[0-9a-f]{32}$/.test(fs.readFileSync(file, 'utf8')); } catch { return false; }
  };
  const settingsFor = (data: ReturnType<typeof read>, entry: CatalogEntry): Profile => panelSettings({
    personLimit: 0, textOutput: false, voiceOutput: false, piOn: false, customOn: true, baseOn: true, toolsOn: true,
    basePrompt: options.basePrompt(), ...(data.profiles[entry.id] || options.defaults(entry)),
    ...(entry.kind === 'web' ? { root: options.webRoot?.read() === true } : {}),
  }, entry);
  const describe = (data: ReturnType<typeof read>, entry: CatalogEntry) => ({
    id: entry.id, label: entry.label, chatId: entry.chatId, chatIds: entry.chatIds || (entry.chatId ? [entry.chatId] : []),
    kind: entry.kind || 'group', notice: options.notice?.(entry) || '', independent: !!data.profiles[entry.id],
    ...(entry.kind === 'web' ? { rootAvailable: options.webRoot?.available === true } : {}),
    ...(entry.kind === 'web' ? { revision: data.revision } : {}), settings: settingsFor(data, entry),
    ...(gateFile(entry) ? { projectTaskGate: gateOpen(gateFile(entry)!) } : {}),
    ...(developmentFile(entry) ? { developmentOn:gateOpen(developmentFile(entry)!) } : {}),
  });
  const view = (data: ReturnType<typeof read>) => ({
    addressingNames: addressingNames(), title: options.title, revision: data.revision,
    profiles: [...entries(data).map(entry => describe(data, entry)), ...(options.web ? [options.web.describe()] : [])]
  });
  const validate = async (input: any, entry: CatalogEntry, resolved?: { levels: string[]; level: string }): Promise<Profile> => {
    if (!input || typeof input !== 'object' || Array.isArray(input)) throw Error('Invalid profile');
    const allowed = ['textOutput', 'voiceOutput', 'voicePreset', 'piOn', 'model', 'thinking', 'systemPrompt', 'character', 'customPrompt', 'customOn', 'basePrompt', 'baseOn', 'toolsOn', 'tail', 'tailOn',
      'memory', 'personLimit', 'memoryLimit', 'backgroundLimit', ...windows.map(([on]) => on), 'replyMode'];
    if (Object.keys(input).some(key => !allowed.includes(key))) throw Error('Unknown profile field');
    for (const key of ['textOutput','voiceOutput']) if (input[key] !== undefined && typeof input[key] !== 'boolean') throw Error('Invalid ' + key);
    if ('voicePreset' in input && (entry.kind !== 'private' || !['gacrux', 'charon-elder'].includes(input.voicePreset))) throw Error('Unknown or non-private voice preset');
    if (input.piOn !== undefined && typeof input.piOn !== 'boolean') throw Error('Invalid piOn');
    const explicit = windows.some(([on]) => on in input);
    if (explicit) {
      if (entry.kind && entry.kind !== 'group') throw Error('Private conversations use Dialogue only');
      if (!Number.isInteger(input.personLimit)) throw Error('Missing participant window');
      for (const [on, count] of windows) {
        if (typeof input[on] !== 'boolean' || (input[on] && !input[count])) throw Error('Invalid ' + on);
      }
    }
    if ((!explicit || 'memory' in input) && typeof input.memory !== 'boolean') throw Error('Invalid memory');
    for (const key of ['systemPrompt', 'customOn', 'baseOn', 'toolsOn', 'tailOn']) if (typeof input[key] !== 'boolean') throw Error('Invalid ' + key);
    for (const [key, limit] of [['basePrompt', 30000], ['character', 8000], ['customPrompt', 20000], ['tail', 4000]] as const) {
      if (typeof input[key] !== 'string' || input[key].length > limit) throw Error('Invalid ' + key);
    }
    if (input.personLimit !== undefined && (!Number.isInteger(input.personLimit) || input.personLimit < 0 || input.personLimit > 500)) throw Error('Person window must be 0 to 500');
    if (entry.kind && entry.kind !== 'group' && input.personLimit) throw Error('Private conversations have no participant window');
    if (!Number.isInteger(input.memoryLimit) || input.memoryLimit < 0 || input.memoryLimit > 500) throw Error('Dialogue window must be 0 to 500');
    if (!Number.isInteger(input.backgroundLimit) || input.backgroundLimit < 0 || input.backgroundLimit > 500) throw Error('Background window must be 0 to 500');
    if (entry.kind && entry.kind !== 'group' && input.backgroundLimit !== 0) throw Error('Private conversations have no group background');
    if (!modes.includes(input.replyMode)) throw Error('Invalid reply mode');
    if (!options.models().includes(input.model)) throw Error('Unknown model');
    const metadata = resolved || await options.thinking(input.model);
    if (!metadata.levels.includes(input.thinking)) throw Error('Unsupported thinking level');
    const profile = Object.fromEntries(allowed.map(key => [key, input[key]])) as Profile;
    if (explicit) profile.memory = windows.some(([on]) => input[on]); // Compatibility summary, not a fourth switch.
    return profile;
  };
  router.get('/', (req, res) => {
    try { res.setHeader('Cache-Control', 'no-store'); const data=read();
      // The Salon needs routing metadata, never prompts or settings.
      res.json(req.query.view==='peers' ? entries(data).map(({id,label,chatId})=>({id,label,chatId})) : view(data)); }
    catch (error) { res.status(503).json({ error: (error as Error).message }); }
  });
  router.get('/pi-reference', async (_req, res) => {
    try {
      const core = '/opt/pi-web-runtime/node_modules/@earendil-works/pi-coding-agent/dist/core/';
      const [{ buildSystemPrompt }, { createCodingToolDefinitions }] = await Promise.all([import(core + 'system-prompt.js'), import(core + 'tools/index.js')]);
      const cwd = '<working directory for this turn>';
      const tools = createCodingToolDefinitions(cwd);
      const options = { cwd, selectedTools: tools.map((t: any) => t.name), toolSnippets: Object.fromEntries(tools.map((t: any) => [t.name, t.promptSnippet])), toolGuidelines: Object.fromEntries(tools.map((t: any) => [t.name, t.promptGuidelines || []])) };
      res.setHeader('Cache-Control', 'no-store'); res.json({ text: buildSystemPrompt(options) });
    } catch { res.status(503).json({ error: 'Installed Pi instructions are unavailable.' }); }
  });
  router.get('/thinking', async (req, res) => {
    try {
      const model = String(req.query.model || '');
      if (!options.models().includes(model)) throw Error('Unknown model');
      res.setHeader('Cache-Control', 'no-store'); res.json(await (req.query.scope === 'web' && options.web ? options.web.thinking(model) : options.thinking(model)));
    } catch (error) { res.status(400).json({ error: (error as Error).message }); }
  });
  function publish(data: any) {
    fs.mkdirSync(options.directory,{recursive:true}); const tmp=file+'.'+crypto.randomUUID()+'.tmp';
    const mode = options.legacyWeb ? 0o600 : 0o640;
    try { fs.writeFileSync(tmp,JSON.stringify(data,null,2),{mode,flag:'wx'}); fs.chmodSync(tmp,mode); fs.renameSync(tmp,file); }
    finally { fs.rmSync(tmp,{force:true}); }
  }
  function roomRequest(req: any) {
    const grant = options.room;
    if (!grant || !plain(req) || req.peer !== grant.peer || !grant.users().includes(req.actor))
      throw Error('CurveLab editor access required');
    const web = req.window === 'curvelab';
    if (web ? !grant.link : (!Number.isSafeInteger(req.message) || req.message <= 0)) throw Error('CurveLab editor access required');
    if (req.action === 'link') {
      if (web || !grant.link || !/^[a-f0-9]{32}$/.test(req.code) || Object.keys(req).length !== 5)
        throw Error('Invalid CurveLab browser link');
      return grant.link(req.actor, req.code);
    }
    const shape: Record<string,string[]> = {read:[], history:[], save:['revision','patch'], undo:['revision','change']};
    if (typeof req.action!=='string' || !Object.hasOwn(shape,req.action)) throw Error('Invalid settings request');
    const fields = ['peer','actor',web ? 'window' : 'message','action',...shape[req.action]];
    if (Object.keys(req).length!==fields.length || !fields.every(k=>Object.hasOwn(req,k))) throw Error('Invalid settings request');
    // Same event loop, revision and atomic publish used by the existing owner profile routes.
    // Do not insert an await between reading the authoritative store and publishing it.
    const data = read();
    const entry = entries(data).find(e=>e.id==='curvelab' && e.chatId===grant.peer && (!e.kind || e.kind==='group'));
    if (!entry || !data.profiles[entry.id]) throw Error('CurveLab must have an active independent profile');
    const current = data.profiles[entry.id];
    const history: RoomChange[] = data.curvelabHistory ?? [];
    if (!Array.isArray(history)) throw Error('Invalid CurveLab history');
    const last = history.at(-1);
    if (req.action==='read') return {revision:data.revision,settings:own(current,roomFields),lastChange:last?.revision??null};
    if (req.action==='history') return {revision:data.revision, changes:history.map(({revision,actor,at,keys,undo})=>({revision,actor,at,keys,undo}))};
    if (req.revision!==data.revision) throw Error('Settings changed. Read the current profile before trying again.');
    let patch = req.patch;
    if (req.action==='undo') {
      if (!last || req.change!==last.revision) throw Error('Only the latest CurveLab change can be undone');
      if (last.keys.some(k=>!roomFields.includes(k) || (current[k]??null)!==last.after[k])) throw Error('The owner edited these fields after this change; refusing to overwrite');
      patch = last.before;
    }
    if (!plain(patch) || Object.keys(patch).length===0 || Object.keys(patch).some(k=>!roomFields.includes(k))) throw Error('Only CurveLab behavior fields can be changed');
    for (const [k,v] of Object.entries(patch)) {
      if (v===null && req.action==='undo') continue; // Restore an absent legacy field.
      if (k in roomText ? typeof v!=='string' || v.length>roomText[k as keyof typeof roomText]
          : roomFlags.includes(k) ? typeof v!=='boolean'
          : k==='replyMode' ? !modes.includes(v as string) || (v==='off' && req.action!=='undo')
          : typeof v!=='number' || !Number.isInteger(v) || v<0 || v>500) throw Error('Invalid CurveLab field: '+k);
    }
    const next = {...current};
    for (const [k,v] of Object.entries(patch)) { if (v===null) delete next[k]; else next[k]=v; }
    if (req.action==='save' && windows.some(([on,count])=>Object.hasOwn(patch,on) || Object.hasOwn(patch,count))) {
      for (const [on,count] of windows) next[on] ??= current.memory && ((current[count]??0)>0);
      if (windows.some(([on,count])=>next[on] && !next[count])) throw Error('An enabled memory window must have a positive size');
      next.memory = windows.some(([on])=>next[on]);
    } else if (req.action==='save' && Object.hasOwn(patch,'memory') && windows.some(([on])=>current[on]!==undefined)) {
      throw Error('Use the individual group memory switches');
    }
    const keys=roomFields.filter(k=>(current[k]??null)!==(next[k]??null));
    if (!keys.length) return {changed:false,revision:data.revision};
    const revision = data.revision+1;
    const change: RoomChange = {revision, actor:req.actor, at:Date.now(), keys,
      before:own(current,keys),after:own(next,keys),...(req.action==='undo'?{undo:req.change}:{})};
    publish({...data,revision,profiles:{...data.profiles,[entry.id]:next},curvelabHistory:[...history,change].slice(-30)});
    return {changed:true,revision,keys};
  }
  const socket=options.room?.socket||options.ownerSocket;
  if (socket) {
    // The existing inspection runtime dir is setgid pi-nikita and not writable by the group.
    // No HTTP route or owner session is granted to the bot.
    fs.rmSync(socket,{force:true});
    const server=net.createServer({allowHalfOpen:true}, s=>{
      const chunks:Buffer[]=[]; let bytes=0;
      s.setTimeout(3000,()=>s.destroy()); s.on('error',()=>s.destroy());
      s.on('data',b=>{bytes+=b.length;if(bytes>96*1024)s.destroy();else chunks.push(b);});
      s.on('end',async()=>{
        let answer;
        try { const request=JSON.parse(Buffer.concat(chunks).toString('utf8'));
          answer=options.ownerReceipt && plain(request) && Object.keys(request).length===1 && Object.hasOwn(request,'ownerReceipt')
            ? await options.ownerReceipt(request.ownerReceipt) : roomRequest(request); }
        catch(e) { answer={error:(e as Error).message.slice(0,200)}; }
        s.end(JSON.stringify(answer)+'\n');
      });
    });
    server.on('error',()=>console.error('CurveLab profile socket unavailable'));
    server.listen(socket,()=>fs.chmodSync(socket,0o660));
    server.unref();
  }
  if(options.bound) router.post('/binding', (req,res) => {
    try {
      if (!req.is('application/json')) return res.sendStatus(415);
      const d=read(), b=req.body, list=entries(d);
      if (d.revision!==b.revision) return res.status(409).json({error:'Reload before changing bindings.'});
      const id=b.peer, fresh=b.id===null;
      if (!(id===null || Number.isSafeInteger(id) && id!==0)) throw Error('Use a numeric Telegram peer ID.');
      let entry=list.find(e=>e.id===b.id);
      if (fresh) {
        if (!id || typeof b.label!=='string' || !b.label.trim() || b.label.length>80) throw Error('A name and peer are required.');
        entry={id:'chat_'+crypto.randomUUID(),label:b.label.trim(),kind:id>0?'private':'group',chatId:null,tailKey:''};
        d.extra=[...(d.extra||[]),entry];
      }
      if (!entry || entry.kind==='private_default' || id!==null && ((entry.kind==='group')!==(id<0))) throw Error('Peer type does not match profile.');
      if (id!==null && list.some(e=>e.id!==entry!.id && e.chatId===id)) throw Error('Peer is already bound in this account.');
      if (entry.chatId!==id) for (const file of [developmentFile(entry),developmentFile({...entry,chatId:id,chatIds:id?[id]:[]})])
        if (file) fs.rmSync(file,{force:true}); // Rebinding never carries an active grant, even when a peer returns.
      d.bindings={...(d.bindings||{}),[entry.id]:id}; d.revision++; publish(d); res.json(view(d));
    } catch(e) { res.status(400).json({error:(e as Error).message}); }
  });
  function readWeb() {
    const data = read();
    const entry = entries(data).find(item => item.kind === 'web');
    if (!entry || !options.legacyWeb) throw Error('Web profile not configured');
    return { data, entry, ...describe(data, entry) };
  }
  async function webThinking(model: string) {
    const { data } = readWeb();
    const metadata = await options.thinking(model);
    const saved = data.thinkingByModel?.[model];
    return { ...metadata, level: metadata.levels.includes(saved) ? saved : metadata.level };
  }
  async function saveWeb(revision: number, patch: unknown, history?: 'reset' | 'restore', compatibility?: Record<string, unknown>, beforeCommit?: () => void) {
    const { data, entry, settings } = readWeb();
    if (revision !== data.revision) throw new ProfileConflict('Settings changed. Reload before saving.');
    if (!plain(patch)) throw Error('Invalid profile');
    const { root, memoryEpoch, memoryResetAt, ...fields } = settings;
    const next = { ...fields, ...(patch as Partial<Profile>) };
    if (!options.models().includes(next.model)) throw Error('Unknown model');
    const metadata = await webThinking(next.model);
    if (!next.thinking || (next.model !== settings.model && !Object.hasOwn(patch as object, 'thinking'))) next.thinking = metadata.level;
    if (entry.kind === 'web' && ![100,200].includes(next.memoryLimit)) throw Error('Web memory limit must be 100 or 200');
    const saved = await validate(next, entry, metadata);
    if (revision !== read().revision) throw new ProfileConflict('Settings changed. Reload before saving.');
    beforeCommit?.();
    saved.memoryEpoch = history ? crypto.randomUUID() : memoryEpoch;
    saved.memoryResetAt = history === 'reset' ? Date.now() : history === 'restore' ? 0 : memoryResetAt;
    publish({ ...data, revision: revision + 1, profiles: { ...data.profiles, [entry.id]: saved },
      compatibility: { ...data.compatibility, ...compatibility },
      thinkingByModel: { ...data.thinkingByModel, [saved.model]: saved.thinking } });
    return saved;
  }
  router.post('/:id', async (req, res) => {
    try {
      if (req.params.id === 'web' && options.web) {
        if (req.body.action === 'root') options.web.setRoot(req, req.body.value);
        else if (req.body.action === 'save') await options.web.save(req.body.revision, req.body.settings);
        else throw Error('Use the Web chat history controls');
        return res.json(view(read()));
      }
      const entry = entries(read()).find(item => item.id === req.params.id);
      if (!entry) return res.status(404).json({ error: 'Unknown conversation' });
      if (req.body.action === 'projectTaskGate' || req.body.action === 'developmentGate') {
        const dev=req.body.action==='developmentGate';
        const file=dev?developmentFile(entry):gateFile(entry), access=dev?options.development:options.projectTasks, value=req.body.value;
        if (!file || !access?.owner(req)) return res.sendStatus(403);
        if (!req.is('application/json') || typeof value !== 'boolean') return res.sendStatus(400);
        if (!value) fs.rmSync(file, {force:true});
        else if (!gateOpen(file)) {
          const token = crypto.randomBytes(16).toString('hex'), tmp = file + '.' + token;
          try { fs.writeFileSync(tmp, token, {mode:0o640,flag:'wx'}); fs.chmodSync(tmp,0o640); fs.renameSync(tmp,file); }
          finally { fs.rmSync(tmp,{force:true}); }
        }
        return res.json(view(read()));
      }
      let next: Profile | undefined;
      let inherited: Profile | undefined;
      if (req.body.action === 'save') next = await validate(req.body.settings, entry);
      else if (req.body.action === 'reset' || req.body.action === 'restore') {
        if (!read().profiles[entry.id]) {
          inherited = options.defaults(entry);
          const metadata = await options.thinking(inherited.model);
          inherited.thinking = metadata.levels.includes(inherited.thinking) ? inherited.thinking : metadata.level;
        }
      } else throw Error('Unknown profile action');
      // Validation awaits metadata. Re-read only afterwards so concurrent saves cannot win silently.
      const data = read();
      if (req.body.revision !== data.revision) return res.status(409).json({ error: 'Settings changed in another tab. Reload before saving.' });
      const previous = data.profiles[entry.id] || inherited || options.defaults(entry);
      if (!next) next = { ...previous };
      else if (next.piOn === undefined) next.piOn = previous.piOn ?? false; // Older panel tabs preserve the setting.
      next.personLimit ??= previous.personLimit ?? 0; // Preserve saved values for older panel tabs.
      if (previous.personOn !== undefined && next.personOn === undefined) {
        // An old tab can edit other fields, but must not silently unpause a saved window.
        if (next.memory !== previous.memory || windows.some(([, count]) => next![count] !== previous[count])) {
          return res.status(409).json({ error: 'Reload this page to change individual memory windows.' });
        }
        for (const [on] of windows) next[on] = previous[on];
      }
      next.textOutput ??= previous.textOutput ?? false;
      next.voiceOutput ??= previous.voiceOutput ?? false;
      if (entry.kind === 'private') next.voicePreset ??= previous.voicePreset; // An older tab must not clear a saved speaker.
      const reset = req.body.action === 'reset';
      const restore = req.body.action === 'restore';
      // Both history actions rotate the generation so Telegram repins its local floor.
      // Old Chat removes the boundary, not the saved limits or window switches.
      // Ordinary saves and first activation preserve the existing conversation.
      next.memoryEpoch = reset || restore ? crypto.randomUUID() : previous.memoryEpoch;
      next.memoryResetAt = reset ? Date.now() : restore ? 0 : previous.memoryResetAt;
      const updated = { ...data, revision: data.revision + 1, profiles: { ...data.profiles, [entry.id]: next } };
      publish(updated);
      res.json(view(updated));
    } catch (error) { res.status(error instanceof ProfileConflict ? 409 : 400).json({ error: (error as Error).message }); }
  });
  function ownerTargets(account:string,currentAccount=false) {
    return entries(read()).map(e=>({
      key:account+'/'+e.id,primary:currentAccount,
      names:[e.label,e.id,account+'/'+e.id,...new Set([e.chatId,...(e.chatIds||[])].filter(id=>id&&Number.isSafeInteger(id)).map(String))],
      // A shared, multi-peer or unbound entry is selectable by name, never inferred as the current chat.
      peer:currentAccount&&e.chatId&&(!e.chatIds||e.chatIds.every(id=>id===e.chatId))?e.chatId:undefined,
      async change(r:any){
        const data=read(),entry=entries(data).find(x=>x.id===e.id&&x.chatId===e.chatId);
        if(!entry)throw Error('Chat binding changed');
        const current=!r.target;
        if(r.operation==='read')return {revision:data.revision,settings:own(settingsFor(data,entry),Object.keys(roomText))};
        const fields=current?Object.keys(roomText):[...roomFields,'textOutput','voiceOutput','voicePreset','model','thinking','piOn','toolsOn'];
        if(!plain(r.patch)||!Object.keys(r.patch).length||Object.keys(r.patch).some(k=>!fields.includes(k)))throw Error('Only ordinary profile settings are editable');
        if(data.revision!==r.revision)throw Error('Settings changed; read again');
        if(entry.kind==='web'){
          if(!options.ownerWebSave)throw Error('Canonical Web writer unavailable');
          await options.ownerWebSave(r.revision,r.patch);return {changed:true,revision:r.revision+1,keys:Object.keys(r.patch)};
        }
        const {memoryEpoch,memoryResetAt,root,...ordinary}=settingsFor(data,entry);
        if(Object.hasOwn(r.patch,'memory') && windows.some(([on])=>on in ordinary))throw Error('Use the individual group memory windows');
        const saved=await validate({...ordinary,...r.patch},entry);
        if(read().revision!==r.revision||r.until<=Math.floor(Date.now()/1000))throw Error('Settings receipt expired or concurrent edit');
        publish({...data,revision:data.revision+1,profiles:{...data.profiles,[entry.id]:{...saved,memoryEpoch,memoryResetAt}}});
        return {changed:true,revision:data.revision+1,keys:Object.keys(r.patch)};
      }
    }));
  }
  return Object.assign(router, { readWeb, saveWeb, webThinking, ownerTargets });
}
