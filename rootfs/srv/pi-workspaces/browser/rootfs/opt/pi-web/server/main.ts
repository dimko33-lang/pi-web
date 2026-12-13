import { spawn } from 'node:child_process';
import { rootAvailable, currentRootMode, setRootMode } from './execution.ts';
import { createChatLive } from './chat-live.ts';
import { createStreamDelivery } from './stream-delivery.ts';
import { createVision } from './vision.ts';
import { chatImages } from './chat-images.ts';
const chatLive = createChatLive();
import os from 'node:os';
import express from 'express';
import { createReasoningAccumulator } from './reasoning-accumulator.ts';
import cookieParser from 'cookie-parser';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  checkRateLimit, screenEpoch, markScreenSession,
  verifyPassword,
  createSession,
  destroySession,
  isAuthenticated,
  hasOwnerSession,
  requireAuth
} from './auth.ts';
import { omitSessionMessage, restoreSessionMessage } from './message-deletion.ts';
import { createTranscriptDeletion, isServerNotice } from './transcript-deletion.ts';
import { createSourceArchive } from './source-archive.ts';
import { createFilesRouter } from './files.ts';
import { nativeVideoSource, type VideoSource } from '/usr/local/lib/pi-telegram/native-video.ts';
import { askAgent, isBusy, clearBusy, resetSession, useSession, currentSession, sessionsDir, webBasePrompt, piContextConfig } from './agent.ts';
import { sessionFile, sessionFiles, readSession, sumFiles, usageForSession, costAsSonnet, listChats, readSessionMessages } from './usage.ts';
import { MODELS, DEFAULT_MODEL, loadSaved, getModel as legacyWebModel, availableModels, terminalCatalog, verifyTerminalModel, PAID_ASTRA } from './models.ts';
import { piContextStatus } from './pi-context.ts';
import { ChatThinking, chatThinking } from './chat-thinking.ts';
import { createConversationProfiles, ProfileConflict } from './conversation-profiles.ts';
import { createCurveWindow } from './curve-window.ts';
import { createOwnerRequestInspection } from './owner-request-inspection.ts';
import { createOpenAIAccountRouter } from './openai-account.ts';
import { getSession, setSession, getMessages, pushMessage, pushNote, updateLastAgent, clearMessages, fillMessages, restoreMessage, deleteMessage, deleteMessageByMatch, deleteMessageByAt, wipeAllMessages } from './history.ts';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT_DIR = path.join(__dirname, '..');
const PUBLIC = path.join(__dirname, '..', 'public');
const DATA_DIR = path.join(__dirname, '..', 'data');
const PORT = Number(process.env.PORT || 5070);
const transcriptDeletion = createTranscriptDeletion(path.join(DATA_DIR, 'transcript-deletions.json'));
const vision = createVision({ origin: `http://127.0.0.1:${PORT}` });

const app = express();

app.set('trust proxy', 'loopback');
app.use(express.json({ limit: '256kb' }));
app.use(cookieParser());

// Local-only browser entry: reject DNS rebinding and cross-origin writes.
app.use((req, res, next) => {
  const hosts = [`127.0.0.1:${PORT}`, `localhost:${PORT}`, ...(process.env.PI_WEB_ALLOWED_HOSTS || '').split(',').filter(Boolean)];
  if (!hosts.includes(req.headers.host || '')) return res.status(403).json({ error: 'Invalid host' });
  if (req.method !== 'GET' && req.headers.origin && !hosts.some(host => req.headers.origin === `${req.protocol}://${host}`)) {
    return res.status(403).json({ error: 'Invalid origin' });
  }
  next();
});

// This delegate route never falls through to the owner's endpoints.
let curveWindow: ReturnType<typeof createCurveWindow> | undefined;
app.use('/curvelab', (req,res,next) => curveWindow ? curveWindow.router(req,res,next) : res.sendStatus(404));

// The private access link establishes a browser session and removes the key
// from the address bar before loading assets or exposing any project API.
app.use(async (req, res, next) => {
  if (req.path === '/' && typeof req.query.key === 'string') {
    const rate = checkRateLimit(req);
    if (!rate.ok) return res.status(429).send('Too many login attempts. Try again later.');
    if (!await verifyPassword(req, req.query.key)) {
      destroySession(req, res);
      return res.status(401).send('Invalid access link.');
    }
    createSession(res);
    res.setHeader('Cache-Control', 'no-store');
    res.setHeader('Referrer-Policy', 'no-referrer');
    return res.redirect('/');
  }
  // This endpoint authenticates its own per-turn bearer capability; it has
  // no browser cookie. Its route also enforces loopback and token validity.
  if (req.path === '/api/vision/capture' && ['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(req.socket.remoteAddress || '')) return next();
  if (!isAuthenticated(req)) {
    res.setHeader('Cache-Control', 'no-store');
    if (req.path === '/' && ['GET', 'HEAD'].includes(req.method)) {
      // A public metadata-only landing page lets link crawlers preview the app
      // without browser cookies. No chat HTML, assets, files or API are exposed.
      res.setHeader('Referrer-Policy', 'no-referrer');
      res.setHeader('X-Robots-Tag', 'noindex, nofollow');
      return res.type('html').send(`<!doctype html><html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark"><title>pi-web</title>
<meta name="description" content="Your private AI chat workspace.">
<link rel="canonical" href="https://@@FORMER_PANEL_HOST@@/">
<meta property="og:type" content="website"><meta property="og:site_name" content="pi-web">
<meta property="og:title" content="pi-web"><meta property="og:description" content="Your private AI chat workspace.">
<meta property="og:url" content="https://@@FORMER_PANEL_HOST@@/">
<meta name="twitter:card" content="summary"><meta name="twitter:title" content="pi-web">
<meta name="twitter:description" content="Your private AI chat workspace.">
</head><body style="background:#353536;color:#ddd;font:16px system-ui;padding:32px">
<h1>pi-web</h1><p>Open your private pi-web access link.</p></body></html>`);
    }
    if (req.path.startsWith('/api/')) return res.status(401).json({ error: 'Authentication required.' });
    return res.status(401).type('html').send('<!doctype html><meta name="color-scheme" content="dark"><title>pi-web</title><body style="background:#000;color:#ccc;font:16px system-ui;padding:32px">Open your private pi-web access link.</body>');
  }
  next();
});

const uploadedFiles = await createFilesRouter({
  directory: path.join(DATA_DIR, 'uploads'), publicDirectory: PUBLIC,
  maxBytes: Number(process.env.PI_WEB_UPLOAD_MAX_MB || 1024) * 1024 ** 2
});
app.use('/files', uploadedFiles);

// --- API ---

app.post('/api/vision/capture', async (req, res) => {
  res.setHeader('Cache-Control', 'no-store');
  if (!['127.0.0.1', '::1', '::ffff:127.0.0.1'].includes(req.socket.remoteAddress || '')) return res.status(403).json({ error: 'Local capture capability required' });
  const token = String(req.headers.authorization || '').replace(/^Bearer /, '');
  try {
    res.json(await vision.screenshot(token, req.body?.target, cookie => isAuthenticated({ cookies: { cl_sid: cookie } })));
  } catch (error) { res.status(403).json({ error: (error as Error).message }); }
});
app.get('/api/chat/images/:name', (req, res) => {
  if (!isAuthenticated(req)) return res.status(401).end();
  const file = chatImages.file(String(req.params.name));
  if (!file) return res.status(404).end();
  res.setHeader('Cache-Control', 'no-store');
  res.setHeader('X-Content-Type-Options', 'nosniff');
  res.sendFile(file);
});

// All app routes below the access-link boundary share the browser session.

app.post('/api/login', async (req, res) => {
  const limit = checkRateLimit(req);
  if (!limit.ok) {
    return res.status(429).json({ error: 'too many attempts', until: limit.until });
  }
  const ok = await verifyPassword(req, req.body?.password);
  if (!ok) return res.status(401).json({ error: 'invalid' });
  grantAll(req, res);
  res.json({ ok: true });
});

app.post('/api/logout', (req, res) => {
  destroySession(req, res);
  res.json({ ok: true });
});

/* Chat operations require the authenticated owner session. */
app.post('/api/chat', async (req, res) => {
  /* Require a valid session established by the access link. */
  if (!isAuthenticated(req)) {
    return res.status(401).json({ error: 'Access key required' });
  }
  const expectedSession = req.body?.expectedSession;
  if (expectedSession !== undefined &&
      (typeof expectedSession !== 'string' || !expectedSession ||
       expectedSession !== currentSession() || expectedSession !== getSession())) {
    return res.status(409).json({ error: 'Conversation changed. Reload the chat before sending.' });
  }
  const isOwner = true;
  /* A stale browser must not unknowingly submit a task with different privileges. */
  let profile: ReturnType<typeof webProfiles.readWeb>['settings'];
  try { profile = webProfiles.readWeb().settings; }
  catch { return res.status(503).json({ error: 'Web profile unavailable' }); }
  const root = hasOwnerSession(req) && profile.root === true;
  if ((root || req.body?.root !== undefined) && req.body?.root !== root) {
    return res.status(409).json({ error: 'Execution privileges changed. Refresh root status before sending.' });
  }

  /* Bound input length to prevent accidental context exhaustion. */
  const MAX_IN_OWNER = 6000;
  const raw = String(req.body?.message || '');
  const message = raw.slice(0, MAX_IN_OWNER).trim();
  if (!message) return res.status(400).json({ error: 'empty' });

  /* Reject overlapping turns instead of queuing them. */
  if (isBusy()) {
    return res.status(409).json({
      error: 'The model is busy with the previous request. Wait for its reply; messages are not queued.'
    });
  }

  let nativeAudio: {path:string; format:string} | undefined;
  let nativeVideo: VideoSource | undefined;
  if (profile.model === PAID_ASTRA && req.body?.uploadId !== undefined) {
    try {
      if (typeof req.body.uploadId !== 'string') throw Error('Invalid upload');
      const file = await uploadedFiles.entry(req.body.uploadId);
      const ext = path.extname(file.localPath).slice(1);
      const format = ['opus','oga'].includes(ext) ? 'ogg' : ext;
      nativeVideo = nativeVideoSource(file.localPath, file.name, file.mime);
      if (!nativeVideo && ['mp3','ogg','wav'].includes(format)) nativeAudio = { path: file.localPath, format };
    } catch { return res.status(400).json({error:'Current upload not found.'}); }
    if (isBusy()) return res.status(409).json({error:'The model is busy. Messages are not queued.'});
  }
  const visionTurn = vision.beginTurn(req.cookies?.cl_sid);
  res.setHeader('Content-Type', 'text/event-stream; charset=utf-8');
  res.setHeader('X-Accel-Buffering', 'no');
  res.setHeader('Cache-Control', 'no-cache');
  res.setHeader('Connection', 'keep-alive');
  res.flushHeaders?.();

  const deliver = (event, data) => {
    if (event === 'beat') chatLive.update(data);
    if (event === 'progress') chatLive.update({ text: data.text });
    if (event === 'done') chatLive.finish({ text: data.reply, tools: data.tools, responseMeta: data.responseMeta });
    if (event === 'error') chatLive.finish({ error: data.message });
    if (!res.destroyed) res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
  };

  const delivery = createStreamDelivery(deliver);
  const send = delivery.send;
  send('start', { busy: isBusy() });
  // Authenticated turns append to the shared transcript.
  if (isOwner) {
    pushMessage('me', message);
    pushMessage('agent', '');
    chatLive.begin(getMessages().at(-1)!.at);
    pushChatChanged('new-message');
  }

  /* Emit elapsed time and activity every two seconds, including silent reasoning. */
  const t0 = Date.now();
  let stage = 'thinking';
  let thinking = '';
  const reasoning = createReasoningAccumulator();
  let tools = [];
  /* Bound reasoning payload size on each heartbeat. */
  const THINK_CHARS = Number(process.env.PI_WEB_THINK_CHARS || 2000);
  let sentThink = 0;   // Reasoning characters already delivered.
  const beat = setInterval(() => {
    /* Send reasoning deltas plus a bounded snapshot for client recovery. */
    const full = thinking.slice(-THINK_CHARS);
    send('beat', {
      seconds: Math.round((Date.now() - t0) / 1000),
      stage,
      thinking: full,
      thinkingLen: thinking.length,
      tools
    });
  }, 2000);

  try {
    const onProgress = (partial) => send('progress', { text: partial });
    const onStage = (st) => {
      stage = st.stage || 'thinking';
      // Replace cumulative snapshots by segment; never append the same snapshot again.
      if (typeof st.thinking === 'string') {
        thinking = reasoning.update(st.thinkingSegment ?? 0, st.thinking);
      }
      // Flush immediately rather than waiting for the next heartbeat.
      send('beat', {
        seconds: Math.round((Date.now() - t0) / 1000),
        stage,
        thinking: thinking.slice(-THINK_CHARS),
        thinkingLen: thinking.length,
        tools
      });
    };
    const onTools = (list) => {
      tools = list;
      send('beat', {
        seconds: Math.round((Date.now() - t0) / 1000),
        stage, thinking: thinking.slice(-THINK_CHARS),
        thinkingLen: thinking.length, tools
      });
    };

    let responseMeta: any;
    const opts = {
      onMetadata: meta => { responseMeta = meta; },
      /* Revocable permission for this turn; no image is attached automatically. */
      vision: visionTurn,
      taskOwner: privatePanel && hasOwnerSession(req) && req.body?.uploadId === undefined,
      notes: privatePanel && hasOwnerSession(req),
      profileSettings: privatePanel && hasOwnerSession(req) ? webSelfEditor(() => hasOwnerSession(req) && !res.destroyed) : undefined,
      profile, root, nativeAudio, nativeVideo,
      onTools
    };
    const reply = await askAgent(message, onProgress, onStage, opts);
    if (thinking.trim()) tools.unshift({ id: 'reasoning', kind: 'reasoning', text: thinking, seconds: Math.round((Date.now() - t0) / 1000) });
    responseMeta = responseMeta ? { ...responseMeta, completedAt: Date.now() } : undefined;
    updateLastAgent(reply, tools, undefined, responseMeta);
    const saved = getMessages();
    send('done', { reply, tools, responseMeta, userAt: saved.at(-2)?.at, agentAt: saved.at(-1)?.at });
    /* Publish the completed turn to other connected clients. */
    pushChatChanged('turn-done');
  } catch (e) {
    updateLastAgent('Error: ' + (e.message || String(e)), undefined, 'server-error');
    send('error', { message: e.message || String(e) });
    pushChatChanged('turn-error');
  } finally {
    vision.endTurn(visionTurn?.token);
    clearInterval(beat);
    delivery.dispose();
    res.end();
  }
});

/* CHAT RECOVERY: persisted transcript and active turn for authenticated clients. */
app.get('/api/chat/history', (req, res) => {
  /* Disable caching so reconnects cannot display a stale transcript. */
  res.setHeader('Cache-Control', 'no-store, no-cache, must-revalidate');
  res.setHeader('Pragma', 'no-cache');
  res.setHeader('Expires', '0');
  if (!isAuthenticated(req)) {
    return res.status(401).json({ messages: [] });
  }
  res.json({ messages: getMessages(), active: chatLive.snapshot()?.active ? chatLive.snapshot() : null });
});

// Each subscriber receives the full current snapshot, including on reconnect.
app.get('/api/chat/live', (req, res) => {
  if (!isAuthenticated(req)) return res.status(401).end();
  res.setHeader('Content-Type', 'text/event-stream; charset=utf-8');
  res.setHeader('Cache-Control', 'no-cache, no-transform');
  res.setHeader('X-Accel-Buffering', 'no');
  res.flushHeaders?.();
  const unsubscribe = chatLive.subscribe(state => {
    if (!res.destroyed) res.write(`data: ${JSON.stringify(state)}\n\n`);
  });
  const ping = setInterval(() => { if (!res.destroyed) res.write(': ping\n\n'); }, 15000);
  res.on('close', () => { clearInterval(ping); unsubscribe(); });
});

/* Transcript edits require authentication and preserve Pi context consistency. */
function canEdit(req) {
  return isAuthenticated(req);
}
function deleteOneMessage(req, res) {
  if (!canEdit(req)) {
    return res.status(401).json({ error: 'auth required' });
  }
  if (isBusy()) return res.status(409).json({ error: 'Wait until the model finishes before deleting messages.' });
  const at = Number(req.body?.at || 0);
  const role = String(req.body?.role || '');
  const text = String(req.body?.text || '');
  const messages = getMessages();
  // Exact timestamps only: the old ten-second tolerance could delete a neighbor.
  let index = at > 0 ? messages.findIndex(m => m.at === at && (!role || m.role === role)) : -1;
  if (!at && text) {
    const matches = messages.map((m, i) => ({ m, i })).filter(({ m }) => m.text === text && (!role || m.role === role));
    if (matches.length === 1) index = matches[0].i;
  } else if (!at && !text && Number.isInteger(req.body?.index)) index = req.body.index;
  const message = messages[index];
  if (!message) return res.status(404).json({ error: 'Message not found. Reload the chat and try again.' });
  try {
    let undoToken = null;
    const file = sessionFile(sessionsDir(), currentSession());
    // Transcript-only notices have no corresponding native model message.
    if (!file || isServerNotice(message, readSessionMessages(file))) {
      undoToken = transcriptDeletion.record(currentSession(), message, index, messages.filter((_, i) => i !== index));
    } else if (message.role === 'me' || message.role === 'agent') {
      undoToken = omitSessionMessage(file, message, index).token;
    }
    const ok = deleteMessage(index);
    pushChatChanged('message-deleted');
    return res.json({ ok, index, undoToken });
  } catch (e) {
    return res.status(409).json({ error: (e as Error).message });
  }
}

app.get('/api/chat/msg/deletion-capability', (req, res) => {
  res.setHeader('Cache-Control', 'no-store');
  if (!canEdit(req)) return res.status(401).json({ error: 'auth required' });
  res.json({ contextDeletion: true, contextUndo: true });
});
app.post('/api/chat/msg/delete', deleteOneMessage);

/* Restore deleted transcript entries. */
app.post('/api/chat/msg/restore', (req, res) => {
  if (!canEdit(req)) {
    return res.status(401).json({ error: 'auth required' });
  }
  if (isBusy()) return res.status(409).json({ error: 'Wait until the model finishes.' });
  try {
    const token = req.body?.token;
    if (typeof token !== 'string') return res.status(400).json({ error: 'No deletion token for this session.' });
    const file = sessionFile(sessionsDir(), currentSession());
    if (!token.startsWith('web-') && !file) return res.status(400).json({ error: 'Model session not found.' });
    const restored = token.startsWith('web-')
      ? transcriptDeletion.restore(currentSession(), token, getMessages())
      : restoreSessionMessage(file!, token);
    restoreMessage(restored.message, restored.index);
    pushChatChanged('message-restored');
    res.json({ ok: true });
  } catch (e) {
    res.status(409).json({ error: (e as Error).message });
  }
});

/* Reset the shared transcript and start a new native session. */
app.post('/api/chat/wipe', (req, res) => {
  if (!isAuthenticated(req)) return res.status(403).json({ error: 'owner only' });
  if (isBusy()) return res.status(409).json({ error: 'Busy' });
  try {
    const removed = wipeAllMessages();
    pushChatChanged('wipe');
    res.json({ ok: true, removed });
  } catch (e) {
    res.status(500).json({ error: (e as Error).message });
  }
});

app.post('/api/chat/reset', (req, res) => {
  if (isBusy()) return res.status(409).json({ error: 'Busy' });
  /* Starting a new shared session requires authentication. */
  if (!isAuthenticated(req)) {
    return res.status(403).json({ error: 'Only the owner can start a new chat' });
  }
  /* Keep the previous native session available in Resume. */
  const id = resetSession();
  setSession(id);           /* Persist the new transcript selection. */
  clearMessages();          /* Ensure the in-memory transcript is empty. */
  pushChatChanged('reset');
  res.json({ ok: true, session: id });
});

/* SESSION INDEX: retain existing hidden IDs for backward-compatible filtering.
   The active deletion endpoint removes session files, rather than hiding them. */
const HIDDEN_FILE = path.join(DATA_DIR, 'chats-hidden.json');
function readHidden(): string[] {
  try {
    const j = JSON.parse(fs.readFileSync(HIDDEN_FILE, 'utf8'));
    return Array.isArray(j) ? j.filter((x) => typeof x === 'string') : [];
  } catch { return []; }
}
app.get('/api/chat/list', requireAuth, (req, res) => {
  if (!isAuthenticated(req)) {
    return res.json({ chats: [], current: null });
  }
  res.setHeader('Cache-Control', 'no-store');
  try {
    const hidden = new Set(readHidden());
    /* Include brief conversations rather than hiding recent sessions in Resume. */
    const chats = listChats(sessionsDir(), { minTurns: 0, limit: 200 })
      .filter((c) => !hidden.has(c.id));
    res.json({ chats, current: getSession() || currentSession() });
  } catch (e) {
    res.status(500).json({ error: (e as Error).message, chats: [] });
  }
});

/* Delete the selected native session file. */
app.post('/api/chat/delete', requireAuth, (req, res) => {
  if (!isAuthenticated(req)) return res.status(403).json({ error: 'Authentication required.' });
  if (isBusy()) return res.status(409).json({ error: 'Wait until the model finishes before deleting a conversation.' });
  const id = String(req.body?.id || '');
  if (!id) return res.status(400).json({ error: 'Missing ID' });
  /* Reject path traversal: session IDs must be plain names. */
  if (!/^[A-Za-z0-9_-]+$/.test(id)) return res.status(400).json({ error: 'Invalid ID' });
  try {
    const file = sessionFile(sessionsDir(), id);
    if (file && fs.existsSync(file)) fs.unlinkSync(file);
    const activeDeleted = id === currentSession() || id === getSession();
    if (activeDeleted) {
      const nextSession = resetSession();
      setSession(nextSession);
      pushChatChanged('conversation-deleted');
    }
    res.json({ ok: true, activeDeleted });
  } catch (e) {
    res.status(500).json({ error: (e as Error).message });
  }
});

/* Resume an existing native Pi session. */
app.post('/api/chat/open', requireAuth, (req, res) => {
  if (!isAuthenticated(req)) {
    return res.status(403).json({ error: 'Owner access required' });
  }
  if (isBusy()) return res.status(409).json({ error: 'Busy' });
  const id = String(req.body?.id || '');
  if (!id) return res.status(400).json({ error: 'Missing ID' });
  try {
    useSession(id);
    setSession(id);
    /* Hydrate the transcript from the native session. */
    const file = sessionFile(sessionsDir(), id);
    const msgs = file ? readSessionMessages(file) : [];
    fillMessages(msgs.map((m) => ({ role: m.role, text: m.text, at: m.at, ...(m.tools ? { tools: m.tools } : {}) })));
    res.json({ ok: true, session: id, messages: msgs.length });
  } catch (e) {
    res.status(400).json({ error: (e as Error).message });
  }
});

/* MODEL SELECTION: catalog availability and the actual execution model. */
app.use('/api/openai/account', createOpenAIAccountRouter(isBusy));

app.get('/api/chat/models', requireAuth, async (req, res) => {
  const status=await terminalCatalog().catch(()=>null);
  res.setHeader('Cache-Control', 'no-store');
  res.json({
    ok: true,
    current: modelId(),
    default: DEFAULT_MODEL,
    terminalAuth: status?.types ?? null,
    models: availableModels(status)
  });
});

app.get('/api/chat/thinking', requireAuth, async (_req, res) => {
  try { res.set('Cache-Control', 'no-store').json(await webThinking(webProfiles.readWeb().settings)); }
  catch (e) { res.status(503).json({ error: (e as Error).message }); }
});
app.post('/api/chat/thinking', requireAuth, async (req, res) => {
  if (!isAuthenticated(req)) return res.status(401).json({ error: 'Authentication required' });
  const current = webProfiles.readWeb();
  if (req.body?.model !== current.settings.model) return res.status(409).json({ error: 'Model changed' });
  if (typeof req.body?.level !== 'string' || !req.body.level) return res.status(400).json({ error: 'Invalid thinking level' });
  try { res.json(await webThinking(await webProfiles.saveWeb(current.data.revision, { thinking: req.body?.level }))); }
  catch (e) { res.status(e instanceof ProfileConflict ? 409 : 400).json({ error: (e as Error).message }); }
});

/* A model change affects the next request, not the already-running Pi process.
   Keep the current session and allow switching while a request is active. */
app.post('/api/chat/model', async (req, res) => {
  const id = String(req.body?.model || '');
  try {
    if (!isAuthenticated(req)) return res.status(401).json({ error: 'Access key required' });
    const start = webProfiles.readWeb();
    const cur = (await saveWebSettings(start.data.revision, { model: id })).model;
    /* Model changes preserve the native session and its conversation context. */
    res.json({ ok: true, current: cur, session: currentSession() });
  } catch (e) {
    res.status(e instanceof ProfileConflict ? 409 : 400).json({ error: (e as Error).message });
  }
});

/* Cancel through the shared process-group lifecycle; keep the lock until exit. */
app.post(['/api/chat/stop', '/api/chat/unlock'], requireAuth, (req, res) => {
  if (!isAuthenticated(req)) return res.status(403).json({ error: 'Owner access required' });
  clearBusy();
  res.json({ ok: true, busy: isBusy(), stopping: isBusy() });
});

/* data/settings.json owns shared settings across devices.
   Browser storage is a startup cache, not the source of truth. */
const SETTINGS_FILE = path.join(DATA_DIR, 'browser-settings.json');
// Installation-owned registry: request parameters never become filesystem paths.
const tgAccounts: {key:string;label:string;data:string;base:string;identity:string;inspection:string;initial:Record<string,number>;catalog?:Parameters<typeof createConversationProfiles>[0]['catalog'];original?:boolean}[] = JSON.parse(fs.readFileSync('/etc/pi-web-instance/telegram-accounts.json','utf8'));
if (tgAccounts.filter(a=>a.original===true).length!==1 || tgAccounts.some(a=>a.key==='web' || ! /^[a-z][a-z0-9_-]{0,31}$/.test(a.key)) || new Set(tgAccounts.map(a=>a.key)).size!==tgAccounts.length) throw Error('Invalid Telegram accounts');
const originalAccount=tgAccounts.find(a=>a.original===true)!;
// A deployment typo must not turn two account names into writers of the same store or ticket.
for (const field of ['data','inspection'] as const) {
  if (new Set(tgAccounts.map(a=>fs.existsSync(a[field])?fs.realpathSync(a[field]):path.resolve(a[field]))).size!==tgAccounts.length) throw Error('Shared Telegram account path: '+field);
}
const privatePanel=Boolean(process.env.PI_WEB_PASSWORD || process.env.PI_WEB_PASSWORD_HASH);
function tgIdentity(a:typeof tgAccounts[number]) { try { return JSON.parse(fs.readFileSync(a.identity,'utf8')).account_id; } catch(e) { if ((e as NodeJS.ErrnoException).code==='ENOENT') return null; throw e; } }
app.get('/api/telegram/accounts',requireAuth,(_req,res)=>res.set('Cache-Control','no-store').json({original:originalAccount.key,accounts:tgAccounts.map(a=>({key:a.key,label:a.label,identity:tgIdentity(a)}))}));
const SETTINGS_DEF = { customOn: true, customPrompt: '', character: '', memory: true, systemPrompt: true, root: false,
  /* How many earlier messages Telegram contexts may include (100 or 200). */
  memoryLimit: 200,
  /* Per-chat tail notes: appended to the very end of each Telegram request. */
  tailPiwep: '', tailDebri: '', tailLightcone: '', tailDirect: '',
  /* Enabled switch lives apart from the text so a note can be toggled without editing. */
  tailPiwepOn: true, tailDebriOn: true, tailLightconeOn: true, tailDirectOn: true };

function readSettings(file = SETTINGS_FILE): any | null {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return null; }
}

const webCompatKeys = ['tailPiwep','tailDebri','tailLightcone','tailDirect','tailPiwepOn','tailDebriOn',
  'tailLightconeOn','tailDirectOn'];
function webCompatibility(source: object) {
  return Object.fromEntries(Object.entries(source).filter(([key, value]) => webCompatKeys.includes(key)
    && (typeof SETTINGS_DEF[key] === 'boolean' ? typeof value === 'boolean' : typeof value === 'string' && value.length <= 4000)));
}
const webProfiles = createConversationProfiles({
  title: 'Web', directory: DATA_DIR, file: SETTINGS_FILE, legacyWeb: true, bound: false,
  webRoot: { available: privatePanel && rootAvailable, read: () => privatePanel && currentRootMode() }, webCompatibility,
  catalog: [{ id: 'web', label: 'Web', chatId: null, kind: 'web', tailKey: '' }],
  basePrompt: webBasePrompt,
  models: () => availableModels(null).map(m => m.id),
  thinking: model => chatThinking.get(model, piContextConfig()),
  saveOwnerWeb: (revision,patch,beforeCommit)=>saveWebSettings(revision,patch,undefined,undefined,beforeCommit),
  defaults: () => {
    const legacy = { ...SETTINGS_DEF, ...(readSettings() || {}) };
    const naked = process.env.PI_WEB_NAKED === '1';
    return { model: legacyWebModel(), thinking: '', systemPrompt: !naked && legacy.systemPrompt !== false,
      character: legacy.character, customPrompt: legacy.customPrompt, customOn: !naked && legacy.customOn !== false,
      memory: legacy.memory !== false, memoryLimit: legacy.memoryLimit, backgroundLimit: 0,
      memoryEpoch: legacy.memoryEpoch || 'initial', memoryResetAt: legacy.memoryResetAt || 0,
      tail: '', tailOn: false, replyMode: 'all' };
  },
});
function modelId() { return webProfiles.readWeb().settings.model; }
async function webThinking(settings: { model: string; thinking: string }) {
  const meta = await chatThinking.get(settings.model, piContextConfig());
  return { ...meta, level: meta.levels.includes(settings.thinking) ? settings.thinking : meta.level };
}
function webSelfEditor(authorized: () => boolean) {
  let revision: number | undefined, attempted = false;
  return async (request: any) => {
    if (!authorized() || !request || typeof request !== 'object' || Array.isArray(request)) throw Error('Owner Web turn required');
    const {action} = request;
    if (action === 'read' && Object.keys(request).length === 1) {
      const result = await webProfiles.operateProfile({action,profile:'web'},false,authorized,true);
      revision = result.revision;
      return result;
    }
    if (action !== 'self_save' || Object.keys(request).length !== 3 || !Object.hasOwn(request,'patch') ||
        !Number.isSafeInteger(request.revision) || request.revision !== revision) throw Error('Read this Web profile in this turn first');
    if (attempted) throw Error('One write per turn. Do not retry an unconfirmed change.');
    attempted = true;
    return webProfiles.operateProfile({...request,profile:'web'},false,authorized,true);
  };
}
async function saveWebSettings(revision: number, patch: unknown, history?: 'reset' | 'restore', compatibility?: Record<string, unknown>, beforeCommit?: () => void) {
  const { settings } = webProfiles.readWeb();
  if (patch && typeof patch === 'object' && 'model' in patch && typeof patch.model === 'string' && patch.model !== settings.model) {
    await verifyTerminalModel(patch.model, false);
  }
  if (isBusy() && (history || (patch && typeof patch === 'object' && 'memory' in patch && patch.memory !== settings.memory))) {
    throw new ProfileConflict('Wait for the active task before changing execution or memory settings');
  }
  return webProfiles.saveWeb(revision, patch, history, compatibility, () => {
    if (isBusy() && (history || patch && typeof patch === 'object' && 'memory' in patch && patch.memory !== settings.memory))
      throw new ProfileConflict('Wait for the active task before changing execution or memory settings');
    beforeCommit?.();
  });
}
function saveWebRoot(req, value: unknown) {
  if (!privatePanel || !hasOwnerSession(req) || !rootAvailable) throw Error('Root is unavailable in this profile');
  if (typeof value !== 'boolean') throw Error('Invalid Root setting');
  if (isBusy()) throw new ProfileConflict('Wait for the active task before changing Root');
  setRootMode(value);
}
function browserSettings() {
  const { data, settings } = webProfiles.readWeb();
  return { ...SETTINGS_DEF, ...webCompatibility(data.compatibility || {}), ...settings };
}

// Only presentation files from the original Salon. Never serve its document root as static content.
const salonRoot=process.env.PI_WEB_SALON_ASSETS || '/var/www/nikita-site';
if(privatePanel) app.get(/^\/nikita\/(app\.js|style\.css|vendor\/(?:marked\.js|purify\.js|plotly\.js|katex\/(?:katex\.min\.(?:js|css)|fonts\/KaTeX_[A-Za-z0-9_-]+\.woff2)))$/,requireAuth,(req,res)=>{
 res.sendFile(req.params[0],{root:salonRoot,dotfiles:'deny'});
});
const telegramProfileRouters = new Map<string, ReturnType<typeof createConversationProfiles>>();
function profileOwner(): number | undefined {
  try {
    const file = '/etc/pi-web-instance/room-grants.json';
    const st = fs.lstatSync(file);
    if (!st.isFile() || st.uid !== 0 || (st.mode & 0o022) || st.size > 4096) return;
    const owner = JSON.parse(fs.readFileSync(file,'utf8')).owner_id;
    if (Number.isSafeInteger(owner) && owner > 0) return owner;
  } catch { /* Missing or unverified grant denies access. */ }
}
function isProfileOwner(actor:unknown) {
  return typeof actor === 'number' && actor === profileOwner();
}
function operateTelegramProfile(req: any) {
  if (!isProfileOwner(req.actor) || !Number.isSafeInteger(req.message) || req.message <= 0 ||
      !Number.isSafeInteger(req.peer) || req.peer === 0 || (req.peer > 0 && req.peer !== req.actor))
    throw Error('Owner profile access required');
  const group = req.peer < 0;
  const fields = ['peer','actor','message','action'];
  if (req.action === 'save' || req.action === 'self_save' && !group) fields.push('revision','patch');
  else if (req.action !== 'read' && !(req.action === 'list' && !group)) throw Error('Invalid profile action');
  if (!group && req.action !== 'list') fields.push('account','profile');
  if (Object.keys(req).length !== fields.length || !fields.every(k=>Object.hasOwn(req,k))) throw Error('Invalid profile request');
  if (req.action === 'list') return {profiles:[{account:'web',id:'web',label:'Web',kind:'web'},
    ...[...telegramProfileRouters].flatMap(([account,router]) => router.profileCatalog().map(p => ({account,...p})))]};
  const key = group ? originalAccount.key : req.account;
  const router = key === 'web' ? webProfiles : telegramProfileRouters.get(key);
  if (!router || !group && typeof req.profile !== 'string') throw Error('Unknown panel profile');
  return router.operateProfile(req,group,()=>isProfileOwner(req.actor));
}
for (const account of tgAccounts) {
 const prefix='/api/telegram/accounts/'+account.key, TG_DATA_DIR=account.data;
 const TG_DEFAULTS_FILE=path.join(TG_DATA_DIR,'settings.json'),tgThinking=new ChatThinking(path.join(TG_DATA_DIR,'chat-thinking.json'));
 if (privatePanel) {
   const inspection=createOwnerRequestInspection(account.inspection);
   app.use(account===originalAccount?[prefix+'/inspection','/api/owner-request-inspection']:prefix+'/inspection',requireAuth,
     (_req,res,next) => accountProfiles.inspectionAvailable() ? next() : res.sendStatus(403), inspection);
 }
 // The original IDs (including named DMs and multi-peer entries) already exist on disk.
 const catalog=account===originalAccount ? JSON.parse(process.env.PI_WEB_CONVERSATION_PROFILES || '[]')
   : account.catalog?.map(e=>({...e,chatId:account.initial[e.id]??null,chatIds:undefined}));
 if(!Array.isArray(catalog)) throw Error('Missing Telegram profile catalog: '+account.key);
 // The private grant is created by the owner after confirming Telegram numeric IDs.
 let room: Parameters<typeof createConversationProfiles>[0]['room'];
 const curvePeer = catalog.find(e=>e.id==='curvelab')?.chatId;
 if (privatePanel && account===originalAccount && Number.isSafeInteger(curvePeer) && curvePeer<0) {
  const file='/etc/pi-web-instance/room-grants.json';
  function users(): number[] {
   try {
    const st=fs.lstatSync(file);
    if (st.isFile() && st.uid===0 && !(st.mode&0o022) && st.size<=4096) {
     const grant=JSON.parse(fs.readFileSync(file,'utf8'));
     if (grant.curvelab_chat===curvePeer && Array.isArray(grant.curvelab_users) && grant.curvelab_users.length<=8
         && grant.curvelab_users.every(id=>Number.isSafeInteger(id) && id>0)) return grant.curvelab_users;
    }
   } catch { /* Missing/unverified grants deny access. */ }
   return [];
  }
  if (users().length) {
   if (privatePanel) curveWindow = createCurveWindow(PUBLIC, path.join(DATA_DIR,'curvelab-window'), users);
   room={socket:path.join(account.inspection,'curvelab-profiles.sock'),peer:curvePeer,users,link:curveWindow?.approve};
  }
 }
 const cone = catalog.find(e => e.id === 'lightcone');
 let lightcone: Parameters<typeof createConversationProfiles>[0]['lightcone'];
 if (privatePanel && account === originalAccount && cone && (!cone.kind || cone.kind === 'group') &&
     typeof cone.chatId === 'number' && Number.isSafeInteger(cone.chatId) && cone.chatId < 0 &&
     (!cone.chatIds || cone.chatIds.every(peer => peer === cone.chatId))) {
   const peer = cone.chatId;
   const users = (): number[] => {
     try {
       const file = '/etc/pi-web-instance/room-grants.json';
       const st = fs.lstatSync(file);
       if (!st.isFile() || st.uid !== 0 || (st.mode & 0o022) || st.size > 4096) return [];
       const grant = JSON.parse(fs.readFileSync(file, 'utf8'));
       const ids = grant.lightcone_users;
       if (grant.lightcone_chat === peer && Array.isArray(ids) && ids.length <= 8 &&
           ids.every(id => Number.isSafeInteger(id) && id > 0)) return ids;
     } catch { /* Missing or unverified grant denies access. */ }
     return [];
   };
   lightcone = {peer, users};
 }
 const accountProfiles = createConversationProfiles({
  directory: TG_DATA_DIR, catalog, bound:account!==originalAccount, room, lightcone,
  telegramReady: () => { const id = tgIdentity(account); return Number.isSafeInteger(id) && id > 0; },
  profileControl: privatePanel && account===originalAccount ? {
    socket:path.join(TG_DATA_DIR,'.lightcone-profiles.sock'),owner:isProfileOwner,operate:operateTelegramProfile
  } : undefined,
  projectTasks: privatePanel && account===originalAccount ? {directory:account.inspection, owner:hasOwnerSession} : undefined,
  // Both account views expose the same owner Web profile, not account-scoped settings.
  web: {
    describe: () => { const { data, entry, ...view } = webProfiles.readWeb(); return view; },
    thinking: model => webProfiles.webThinking(model),
    save: (revision, patch) => saveWebSettings(revision, patch),
    setRoot: saveWebRoot,
  },
  title:account===originalAccount?(process.env.PI_WEB_CONVERSATION_TITLE || 'Conversations'):account.label,
  basePrompt: () => {
    const source = account.base;
    if (!source) throw Error('Shared base prompt is not configured');
    return fs.readFileSync(source, 'utf8');
  },
  models: () => {
    const enabled: string[] = JSON.parse(fs.readFileSync(path.join(ROOT_DIR, 'models.json'), 'utf8'));
    return MODELS.map(model => model.id).filter(id => enabled.includes(id));
  },
  thinking: model => tgThinking.get(model, piContextConfig()),
  defaults: entry => {
    const saved = { ...SETTINGS_DEF, ...(readSettings(TG_DEFAULTS_FILE) || {}) };
    const tgModel = loadSaved(path.join(TG_DATA_DIR, 'model.txt'));
    let thinking: Record<string, string> = {};
    try { thinking = JSON.parse(fs.readFileSync(path.join(TG_DATA_DIR, 'chat-thinking.json'), 'utf8')); } catch { /* No saved effort. */ }
    const privateConversation = entry.kind === 'private' || entry.kind === 'private_default';
    let modes: Record<string, string> = {};
    try { modes = JSON.parse(fs.readFileSync(path.join(TG_DATA_DIR, 'addressing.json'), 'utf8')).chatModes || {}; }
    catch (error) { if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error; }
    return { model: tgModel, thinking: thinking[tgModel] || '', systemPrompt: saved.systemPrompt !== false,
      character: saved.character, customPrompt: saved.customPrompt,
      tail: saved[entry.tailKey] || '', tailOn: saved[entry.tailKey + 'On'] !== false,
      memory: saved.memory !== false, memoryLimit: Math.min(100, saved.memoryLimit),
      backgroundLimit: privateConversation ? 0 : entry.backgroundLimit ?? 100,
      replyMode: privateConversation ? 'all' : modes[String(entry.chatId)] || 'mention_reply',
      memoryEpoch: saved.memoryEpoch || 'initial', memoryResetAt: saved.memoryResetAt || 0 };
  }
});
 telegramProfileRouters.set(account.key,accountProfiles);
 app.use(account===originalAccount?[prefix+'/profiles','/api/conversation-profiles']:prefix+'/profiles',requireAuth,accountProfiles);
}
// Each native document still passes the original owner gate. Only top-level browser
// navigations use the two-screen host; readers, embedded clients and APIs stay native.
function ownerScreen(req,res,file,screen){
  res.setHeader('Cache-Control','no-store');
  const sid=req.cookies?.cl_sid;
  if(req.get('sec-fetch-dest')!=='document'||!sid||!isAuthenticated(req)||!(req.secure||req.get('x-forwarded-proto')==='https')||Object.keys(req.query).some(k=>screen!=='profiles'||!['chat','account'].includes(k)))return res.sendFile(path.join(PUBLIC,file));
  const account=screen==='profiles'?(req.query.account??originalAccount.key):'';
  const params=new URLSearchParams({account}); if(typeof req.query.chat==='string'&&/^[a-zA-Z0-9_-]{1,80}$/.test(req.query.chat))params.set('chat',req.query.chat);
  const src=screen==='chat'?'/':'/profiles?'+params.toString().replaceAll('&','&amp;');
  if(screen==='profiles')screen='profiles:'+account;
  markScreenSession(res,sid);
  res.setHeader('Content-Security-Policy',"frame-src 'self'; frame-ancestors 'none'; script-src 'self'; base-uri 'none'; object-src 'none'");
  res.setHeader('Vary','Sec-Fetch-Dest');
  return res.type('html').send(`<!doctype html><html style="color-scheme:dark;background:#141414" data-original="${originalAccount.key}" data-epoch="${screenEpoch(sid)}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Nikita</title><link rel="icon" href="/favicon.svg"><style>html,body{margin:0;width:100%;height:100%;overflow:hidden;background:#141414;color-scheme:dark}iframe{position:fixed;inset:0;width:100%;height:100%;border:0;background:#141414;color-scheme:dark}iframe:not([data-ready]),iframe[inert]{visibility:hidden;pointer-events:none}</style><script src="/screen-host.js" defer></script><body><iframe id="initial-screen" title="${screen}" allowfullscreen src="${src}"></iframe></body></html>`);
}
app.get('/api/screen-session',(req,res)=>{res.setHeader('Cache-Control','no-store');if(!isAuthenticated(req)||!req.cookies?.cl_sid)return res.sendStatus(401);res.setHeader('X-Pi-Screen-Epoch',screenEpoch(req.cookies.cl_sid));return res.status(204).end();});
app.get('/profiles', requireAuth, (req,res)=>{ if(req.query.account!==undefined&&!tgAccounts.some(a=>a.key===req.query.account))return res.sendStatus(404); return ownerScreen(req,res,'conversation-profiles.html','profiles'); });

app.get('/api/settings', requireAuth, (req, res) => {
  res.setHeader('Cache-Control', 'no-store');
  res.json({ ok: true, exists: fs.existsSync(SETTINGS_FILE),
    capabilities: { root: rootAvailable && hasOwnerSession(req), tools: true }, busy: isBusy(),
    settings: browserSettings() });
});

app.post('/api/settings', requireAuth, async (req, res) => {
  if (['piOn', 'character', 'customPrompt', 'customOn', 'systemPrompt', 'tailPiwep', 'tailDebri', 'tailLightcone', 'tailDirect',
       'tailPiwepOn', 'tailDebriOn', 'tailLightconeOn', 'tailDirectOn']
      .some(key => req.body?.[key] !== undefined)
      && req.body?.personalitySchema !== 1) {
    return res.status(409).json({ error: 'Reload this page before changing shared personality settings' });
  }
  if (req.body?.root === true && (!rootAvailable || !hasOwnerSession(req))) {
    return res.status(403).json({ error: 'Server administration is unavailable' });
  }
  if (req.body?.memoryLimit !== undefined && ![100, 200].includes(Number(req.body.memoryLimit))) {
    return res.status(400).json({ error: 'Memory window must be 100 or 200 messages' });
  }
  try {
    const { data } = webProfiles.readWeb();
    const keys = ['piOn','customPrompt','customOn','character','systemPrompt','memory','memoryLimit'];
    const patch = Object.fromEntries(Object.entries(req.body || {}).filter(([k]) => keys.includes(k)));
    if ('memoryLimit' in patch) patch.memoryLimit = Number(patch.memoryLimit);
    const compatibility = webCompatibility(req.body || {});
    if (req.body?.root !== undefined) {
      if (Object.keys(patch).length || Object.keys(compatibility).length) throw Error('Save Root separately');
      saveWebRoot(req, req.body.root);
    } else if (Object.keys(patch).length || Object.keys(compatibility).length) {
      await saveWebSettings(data.revision, patch, undefined, compatibility);
    }
    res.json({ ok: true, capabilities: { root: rootAvailable && hasOwnerSession(req), tools: true }, settings: browserSettings() });
  } catch (e) {
    res.status(e instanceof ProfileConflict ? 409 : 400).json({ error: (e as Error).message });
  }
});

/* Forget the conversation: a new epoch whose checkpoint is 'now'. */
app.post(['/api/memory/new', '/api/memory/restore'], requireAuth, async (req, res) => {
  if (!isAuthenticated(req)) return res.status(403).json({ error: 'Owner access required' });
  try {
    await saveWebSettings(webProfiles.readWeb().data.revision, { memory: true }, req.path.endsWith('/new') ? 'reset' : 'restore');
    const id = resetSession();
    setSession(id);
    clearMessages();
    pushChatChanged('reset');
    res.json({ ok: true, settings: browserSettings(), session: id });
  } catch (e) {
    res.status(e instanceof ProfileConflict ? 409 : 400).json({ error: (e as Error).message });
  }
});

app.get('/api/chat/usage', requireAuth, async (req, res) => {
  res.setHeader('Cache-Control', 'no-store');
  try {
    /* Keep current-session usage separate from all-time totals. */
    const dir = sessionsDir();
    const active = currentSession();
    const selectedModel = modelId();
    const list = sessionFiles(dir);

    // Current-session status metrics.
    const cur = usageForSession(dir, active);

    // Aggregate totals for the tooltip.
    const all = sumFiles(list);

    // Models contributing to current-session totals.
    const perModel: Record<string, number> = {};
    const curFile = sessionFile(dir, active);
    if (curFile) {
      for (const [k, v] of Object.entries(readSession(curFile).byModel)) {
        perModel[k] = (perModel[k] || 0) + v.cost;
      }
    }

    const contextUsage = await piContextStatus.read(active, selectedModel, curFile, piContextConfig(), isBusy());
    const thinkingState = await webThinking(webProfiles.readWeb().settings);
    // Do not deliver an old model/session snapshot after an asynchronous restoration.
    if (active !== currentSession() || selectedModel !== modelId()) {
      res.json({ ok: false });
      return;
    }
    res.json({
      ok: true,
      session: active,
      model: selectedModel,
      thinking: thinkingState.level,
      sessions: list.length,
      perModel,
      // Reference-model estimate for current-session tokens.
      costSonnet: costAsSonnet(cur),
      // All-time tooltip totals.
      allTime: {
        cost: Number(all.cost.toFixed(4)),
        tokens: all.tokens,
        turns: all.turns,
        costSonnet: Number(costAsSonnet(all).toFixed(2))
      },
      ...cur,
      context: contextUsage.tokens,
      contextWindow: contextUsage.contextWindow,
      contextPercent: contextUsage.percent
    });
  } catch (e) {
    res.json({ ok: false, error: (e as Error).message });
  }
});



app.get('/api/chat/status', (req, res) => {
  res.setHeader('Cache-Control', 'no-store');
  res.json({ ok: isAuthenticated(req) });
});

/* Password or access-link login establishes the owner session. */
function grantAll(req, res) {
  createSession(res);
}

// Push source-change notifications to connected browsers.
// File-change events avoid browser polling.
const fileListeners = new Set();

function pushFileChanged(reason) {
  const payload = { at: Date.now(), reason: reason || 'change' };
  for (const res of fileListeners) {
    try {
      res.write('event: file\ndata: ' + JSON.stringify(payload) + '\n\n');
    } catch { /* Client disconnected. */ }
  }
}

/* Broadcast transcript changes to authenticated control-panel tabs. */
function pushChatChanged(reason: string, text = '') {
  const payload = { at: Date.now(), reason: reason || 'chat', text };
  for (const res of fileListeners) {
    try {
      res.write('event: chat\ndata: ' + JSON.stringify(payload) + '\n\n');
    } catch { /* Client disconnected. */ }
  }
}

app.get('/api/watch', requireAuth, (req, res) => {
  res.setHeader('Content-Type', 'text/event-stream; charset=utf-8');
  res.setHeader('Cache-Control', 'no-cache, no-transform');
  res.setHeader('Connection', 'keep-alive');
  res.setHeader('X-Accel-Buffering', 'no');   // Disable nginx response buffering.
  res.flushHeaders?.();
  fileListeners.add(res);

  // Confirm the channel immediately.
  res.write('event: ready\ndata: {}\n\n');
  const ping = setInterval(() => {
    try { res.write(': ping\n\n'); } catch { /* ignore */ }
  }, 20000);

  req.on('close', () => {
    clearInterval(ping);
    fileListeners.delete(res);
  });
});


let exportingSource = false;
app.get('/api/project/download/source', async (req, res) => {
  if (!isAuthenticated(req)) return res.status(401).json({ error: 'Authentication required.' });
  if (isBusy()) return res.status(409).json({ error: 'Wait until the agent finishes before saving the project.' });
  if (exportingSource) return res.status(409).json({ error: 'A backup is already being created.' });
  exportingSource = true;
  try {
    const archive = await createSourceArchive(ROOT_DIR);
    res.setHeader('Cache-Control', 'no-store');
    res.download(archive.file, archive.name, () => { void archive.cleanup(); exportingSource = false; });
  } catch (error) {
    exportingSource = false;
    if (!res.headersSent) res.status(500).json({ error: 'Could not create the source backup.' });
    console.error('[source-backup]', error);
  }
});

app.get('/api/version', (_req, res) => res.json({ version: 'standalone-chat' }));
app.use(express.static(PUBLIC, { index: false, etag: false, lastModified: false }));
app.get('/', (req, res) => {
  if (!isAuthenticated(req)) return res.status(401).send('Authentication required');
  res.setHeader('Cache-Control', 'no-store');
  return ownerScreen(req,res,'chat.html','chat');
});
app.listen(PORT, '127.0.0.1', () => console.log(`Pi Chat on http://127.0.0.1:${PORT}/`));
