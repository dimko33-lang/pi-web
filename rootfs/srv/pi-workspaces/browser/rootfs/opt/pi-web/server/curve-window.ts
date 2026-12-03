import crypto from 'node:crypto';
import express from 'express';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import { createInterface } from 'node:readline';
import { createCurveSession, curveSessionActor } from './auth.ts';
import { createChatImages } from './chat-images.ts';
import { createChatLive } from './chat-live.ts';
import { projectPiEvents } from './pi-turn-events.ts';
import { createReasoningAccumulator } from './reasoning-accumulator.ts';
import { createStreamDelivery } from './stream-delivery.ts';

const prefix = '/curvelab';
const proof = '__Host-curve_link';
const cookie = { httpOnly: true, secure: true, sameSite: 'strict' as const, path: '/' };
const maxAge = 5 * 60 * 1000;
const turnSocket = '/run/pi-curvelab-web/turn.sock';

export function createCurveWindow(assets: string, data: string, users: () => readonly number[], endpoint = turnSocket) {
  const router = express.Router();
  const links = new Map<string, { secret: string; expires: number; actor?: number }>();
  const workspaces = new Map<number, ReturnType<typeof workspace>>();
  function approve(actor: number, code: string) {
    const link = links.get(code);
    if (!link || link.expires <= Date.now() || link.actor || !users().includes(actor)) throw Error('CurveLab browser link expired');
    link.actor = actor;
    return { accepted: true };
  }
  function workspace(actor: number) {
    const folder = path.join(data, String(actor)), file = path.join(folder, 'chat.json');
    let messages: any[] = [];
    try { const saved = JSON.parse(fs.readFileSync(file, 'utf8')); if (Array.isArray(saved)) messages = saved.slice(-60); } catch { /* No previous turns. */ }
    function save() {
      fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
      const tmp = file + '.next';
      try { fs.writeFileSync(tmp, JSON.stringify(messages.slice(-60)), { mode: 0o600 }); fs.renameSync(tmp, file); }
      finally { fs.rmSync(tmp, { force: true }); }
    }
    return { messages, save, images: createChatImages(path.join(folder, 'images'), prefix + '/api/chat/images/'),
      live: createChatLive(), socket: null as net.Socket|null };
  }
  router.use((req,res,next) => {
    res.set({ 'Cache-Control':'no-store', 'Referrer-Policy':'same-origin', 'X-Content-Type-Options':'nosniff', 'X-Robots-Tag':'noindex, nofollow' });
    if (!req.secure || (req.method !== 'GET' && req.method !== 'HEAD' && req.get('origin') !== 'https://' + req.get('host')))
      return res.sendStatus(403);
    next();
  });
  router.post('/link', (req,res) => {
    const now = Date.now();
    for (const [k,v] of links) if (v.expires <= now) links.delete(k);
    if (links.size >= 128) return res.sendStatus(429);
    const old = findLink(req);
    if (old) links.delete(old.key);
    const key = crypto.randomBytes(16).toString('hex'), secret = crypto.randomBytes(24).toString('hex');
    links.set(key, { secret, expires: now + maxAge });
    res.cookie(proof, key + '.' + secret, { ...cookie, maxAge });
    res.redirect(303, prefix + '/');
  });
  function findLink(req) {
    const token = req.cookies?.[proof];
    if (typeof token !== 'string' || !/^[a-f0-9]{32}\.[a-f0-9]{48}$/.test(token)) return;
    const [key, secret] = token.split('.');
    const item = links.get(key);
    if (item && item.expires > Date.now() && crypto.timingSafeEqual(Buffer.from(secret), Buffer.from(item.secret))) return { key, item };
  }
  const actorFor = req => {
    const actor = curveSessionActor(req);
    return actor && users().includes(actor) ? actor : undefined;
  };
  const template = fs.readFileSync(path.join(assets, 'chat.html'), 'utf8');
  const passed = new Set<string>(['fullscreen-control.js']);
  const html = template
    .replace('<body data-chat-appearance="chat">', '<body data-chat-appearance="chat" data-project-window="curvelab">')
    .replace(/<title>[^<]+<\/title>/, '<title>CurveLab · Nikita</title>')
    .replace('</head>', '<style>#chatFilesX,#chatNew,#chatUsage,.mpop-modes,#chatPopList .mpop-item:not([data-act="reasoning"]){display:none!important}</style></head>')
    .replace(/<nav class="reader-nav"[^>]*>.*?<\/nav>/s, '')
    .replace('href="/profiles" title="Conversation settings"><span>Nikita', 'href="/curvelab/" title="CurveLab workspace"><span>CurveLab')
    .replace(/<script src="\/(?:source-save|chat-message-actions|chat-thinking)\.js[^\"]*"[^>]*><\/script>/g, '')
    .replace(/((?:src|href)="\/)((?:[a-z0-9-]+\/)*[a-zA-Z0-9_.-]+\.(?:js|css|woff2))(?=["?])/g, (_m, attr, file) => {
      passed.add(file); return attr.slice(0,-1) + prefix + '/assets/' + file;
    });
  router.get('/', (req,res) => {
    if (actorFor(req)) return res.type('html').send(html);
    const link = findLink(req);
    if (link?.item.actor && users().includes(link.item.actor)) {
      links.delete(link.key); res.clearCookie(proof, cookie); createCurveSession(req, res, link.item.actor);
      return res.redirect(303, prefix + '/');
    }
    res.type('html').send('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta name="color-scheme" content="dark"><title>CurveLab</title><h1>CurveLab</h1>' +
      (link ? `<p>Send this one-time code yourself in the CurveLab Telegram chat, then return here.</p><pre>/curveweb ${link.key}</pre><p><a href="${prefix}/">Continue</a></p>` :
        `<form method="post" action="${prefix}/link"><button>Link this browser via CurveLab Telegram</button></form>`));
  });
  router.use((req,res,next) => {
    const actor = actorFor(req);
    if (!actor) return res.sendStatus(401);
    res.locals.actor = actor;
    if (!workspaces.has(actor)) workspaces.set(actor, workspace(actor));
    res.locals.workspace = workspaces.get(actor);
    next();
  });
  router.get(/^\/assets\/(.+)$/, (req,res) => {
    const file = req.params[0];
    if (!passed.has(file) && !/^vendor\/katex\/fonts\/KaTeX_[A-Za-z0-9_-]+\.woff2$/.test(file)) return res.sendStatus(404);
    res.sendFile(file, { root: assets, dotfiles: 'deny' });
  });
  router.get('/api/chat/status', (_req,res) => res.json({ ok: true, busy: Boolean(res.locals.workspace.socket) }));
  router.get('/api/chat/history', (_req,res) => {
    const work = res.locals.workspace, active = work.live.snapshot();
    res.json({ messages: work.messages, active: active?.active ? active : null });
  });
  router.get('/api/chat/images/:name', (req,res) => {
    const file = res.locals.workspace.images.file(req.params.name);
    return file ? res.sendFile(file) : res.sendStatus(404);
  });
  router.get('/api/chat/live', (req,res) => {
    res.set({ 'Content-Type':'text/event-stream; charset=utf-8', 'X-Accel-Buffering':'no' }).flushHeaders();
    const unsub = res.locals.workspace.live.subscribe(state => {
      if (!actorFor(req)) return res.end();
      if (!res.destroyed) res.write(`data: ${JSON.stringify(state)}\n\n`);
    });
    const heartbeat = setInterval(() => actorFor(req) ? res.write(': ping\n\n') : res.end(), 15000);
    res.once('close', () => { unsub(); clearInterval(heartbeat); });
  });
  router.post('/api/chat/stop', (_req,res) => { res.locals.workspace.socket?.destroy(); res.json({ ok: true }); });
  router.post('/api/chat', async (req,res) => {
    const work = res.locals.workspace, actor = res.locals.actor;
    if (work.socket) return res.status(409).json({ error:'CurveLab turn already in progress.' });
    const message = typeof req.body?.message === 'string' && req.body.message.trim();
    if (!message || message.length > 6000) return res.status(400).json({ error:'A message of 1–6000 characters is required.' });
    const context = work.messages.slice(-12).filter(m => m.role === 'me' || m.role === 'agent')
      .map(m => ({ role:m.role, text:String(m.text).slice(0,1000), at:m.at }));
    const userAt = Date.now(), agentAt = userAt + 1;
    work.messages.push({ role:'me', text:message, at:userAt });
    work.live.begin(agentAt);
    res.set({ 'Content-Type':'text/event-stream; charset=utf-8', 'X-Accel-Buffering':'no' }).flushHeaders();
    const delivery = createStreamDelivery((event,data) => {
      if (event === 'beat') work.live.update(data);
      if (event === 'progress') work.live.update({ text: data.text });
      if (event === 'done') work.live.finish({ text:data.reply, tools:data.tools });
      if (event === 'error') work.live.finish({ error:data.message });
      if (!res.destroyed && actorFor(req) === actor) res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
    });
    const thinking = createReasoningAccumulator();
    let visible = '', tools: any[] = [], reply: string|undefined;
    const beat = () => delivery.send('beat', { stage:'thinking', thinking:visible.slice(-2000), tools, seconds:Math.floor((Date.now()-userAt)/1000) });
    const projection = projectPiEvents(work.images, text => delivery.send('progress', { text }),
      ({ thinkingSegment, thinking: value }) => { visible = thinking.update(thinkingSegment, value); beat(); },
      value => { tools = value; beat(); });
    const socket = work.socket = net.createConnection(endpoint);
    const deadline = setInterval(() => { if (!actorFor(req)) socket.destroy(); else beat(); }, 2000);
    socket.setEncoding('utf8');
    socket.setTimeout(360000, () => socket.destroy());
    socket.on('error', () => socket.destroy());
    socket.once('connect', () => socket.write(JSON.stringify({ actor, message, context }) + '\n'));
    delivery.send('start', { busy:true });
    try {
      for await (const line of createInterface({ input:socket, crlfDelay:Infinity })) {
        if (actorFor(req) !== actor || line.length > 1600000) throw Error('CurveLab turn no longer authorized.');
        const event = JSON.parse(line);
        if (event.type === 'window_error') throw Error(event.message);
        if (event.type === 'window_done') { reply = event.text; break; }
        projection.accept(event);
      }
      if (typeof reply !== 'string') throw Error('CurveLab turn stopped or broker unavailable.');
      if (visible.trim()) tools.unshift({ id:'reasoning', kind:'reasoning', text:visible });
      work.messages.push({ role:'agent', text:reply, tools, at:agentAt });
      work.messages.splice(0, Math.max(0, work.messages.length - 60));
      work.save();
      delivery.send('done', { reply, tools, userAt, agentAt });
    } catch (error) {
      delivery.send('error', { message: (error as Error).message });
    } finally {
      socket.destroy(); work.socket = null; clearInterval(deadline); delivery.dispose(); res.end();
    }
  });
  router.use((_req,res) => res.sendStatus(404));
  return { router, approve };
}
