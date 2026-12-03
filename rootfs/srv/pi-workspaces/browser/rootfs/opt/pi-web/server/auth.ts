import './legacy-compat.ts';
import bcrypt from 'bcryptjs';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

/* AUTH CONFIGURATION: password environment, browser sessions and request checks.
   No configured credentials means open access. Hash-only configuration needs
   separate review: PASSWORD_HASH initialization currently depends on PASSWORD. */
const PASSWORD = process.env.PI_WEB_PASSWORD || '';
const PASSWORD_HASH = PASSWORD
  ? (process.env.PI_WEB_PASSWORD_HASH || bcrypt.hashSync(PASSWORD, 10))
  : '';

// Browser sessions expire after seven days.
const SESSION_TTL_MS = 1000 * 60 * 60 * 24 * 7;

/* SESSION STORAGE: persist browser sessions across process restarts. */
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SESS_FILE = path.join(__dirname, '..', 'data', 'sessions.json');

const CURVE_COOKIE = '__Host-curve_sid';
const curveSessions = new Map<string, { actor: number; expires: number }>();

function loadSessions(): Map<string, number> {
  try {
    const raw = JSON.parse(fs.readFileSync(SESS_FILE, 'utf8'));
    const now = Date.now();
    if (raw?.__curve && typeof raw.__curve === 'object') {
      for (const [sid, value] of Object.entries(raw.__curve) as [string, any][]) {
        if (/^[a-f0-9]{48}$/.test(sid) && Number.isSafeInteger(value?.actor) && value.actor > 0 && value.expires > now)
          curveSessions.set(sid, { actor: value.actor, expires: value.expires });
      }
    }
    return new Map(Object.entries(raw).filter(([sid, exp]) => /^[a-f0-9]{48}$/.test(sid) && Number(exp) > now) as [string, number][]);
  } catch {
    return new Map();
  }
}

const sessions = loadSessions();

/* SESSION INVALIDATION: a credential fingerprint change clears sessions at startup. */
const PASS_PRINT = crypto.createHash('sha256').update(PASSWORD || process.env.PI_WEB_PASSWORD_HASH || '').digest('hex').slice(0, 16);

/* Compare the configured credentials with the persisted fingerprint. */
(function dropStaleSessions() {
  try {
    const raw = JSON.parse(fs.readFileSync(SESS_FILE, "utf8"));
    const savedPrint = raw && typeof raw.__print === "string" ? raw.__print : "";
    /* Missing legacy fingerprints also invalidate existing sessions. */
    if (savedPrint !== PASS_PRINT) {
      sessions.clear();
      curveSessions.clear();
      fs.writeFileSync(SESS_FILE, JSON.stringify({ __print: PASS_PRINT }));
      console.log("[auth] credentials changed; all sessions invalidated");
    }
  } catch { /* No readable session file to invalidate. */ }
})();

function saveSessions() {
  try {
    fs.mkdirSync(path.dirname(SESS_FILE), { recursive: true });
    fs.writeFileSync(SESS_FILE, JSON.stringify({ __print: PASS_PRINT, ...Object.fromEntries(sessions), __curve: Object.fromEntries(curveSessions) }), { mode: 0o600 });
  } catch { /* Session persistence is best-effort. */ }
}

/* LOGIN ATTEMPTS: per-IP failure counter and temporary blocking. */
const attempts = new Map();
const MAX_ATTEMPTS = 8;
const BLOCK_MS = 1000 * 60 * 10;

function ipOf(req) {
  return (req.ip || req.socket.remoteAddress || 'unknown').replace(/^::ffff:/, '');
}

export function checkRateLimit(req) {
  const ip = ipOf(req);
  const rec = attempts.get(ip);
  if (!rec) return { ok: true };
  if (rec.blockedUntil && rec.blockedUntil > Date.now()) {
    return { ok: false, until: rec.blockedUntil };
  }
  return { ok: true };
}

function noteFailure(req) {
  const ip = ipOf(req);
  const rec = attempts.get(ip) || { count: 0, blockedUntil: 0 };
  rec.count += 1;
  if (rec.count >= MAX_ATTEMPTS) {
    rec.blockedUntil = Date.now() + BLOCK_MS;
    rec.count = 0;
  }
  attempts.set(ip, rec);
}

function clearFailures(req) {
  attempts.delete(ipOf(req));
}

export async function verifyPassword(req, password) {
  if (!PASSWORD && !process.env.PI_WEB_PASSWORD_HASH) return true;  // No configured credentials: allow access.
  if (typeof password !== 'string' || !password) return false;
  const ok = await bcrypt.compare(password, PASSWORD_HASH);
  if (!ok) noteFailure(req);
  else clearFailures(req);
  return ok;
}

// Public continuity marker only; never accepted as an authentication credential.
export function screenEpoch(sid) { return crypto.createHash('sha256').update('screen-epoch:'+sid).digest('hex').slice(0,32); }
export function markScreenSession(res,sid) {
  res.cookie('__Host-pi-view',screenEpoch(sid),{secure:true,sameSite:'strict',path:'/'});
}
export function createSession(res) {
  const sid = crypto.randomBytes(24).toString('hex');
  sessions.set(sid, Date.now() + SESSION_TTL_MS);
  saveSessions();
  /* COOKIE POLICY: HTTPS uses Secure + SameSite=None for embedded access.
     Local HTTP uses SameSite=Lax without Secure so browsers retain the cookie. */
  const secure = !!(res.req && (res.req.secure || res.req.headers['x-forwarded-proto'] === 'https'));
  res.cookie('cl_sid', sid, {
    httpOnly: true,
    sameSite: secure ? 'none' : 'lax',
    secure,
    maxAge: SESSION_TTL_MS,
    path: '/'
  });
  if (secure) markScreenSession(res,sid);
  return sid;
}

// Use the existing browser session store, but an independent, non-owner scope.
export function createCurveSession(req, res, actor: number) {
  if (!req.secure || !Number.isSafeInteger(actor) || actor <= 0) throw Error('Secure CurveLab login required');
  const now = Date.now(), age = 8 * 60 * 60 * 1000;
  for (const [sid, session] of curveSessions) if (session.expires <= now) curveSessions.delete(sid);
  const old = req.cookies?.[CURVE_COOKIE];
  if (typeof old === 'string') curveSessions.delete(old);
  const sid = crypto.randomBytes(24).toString('hex');
  curveSessions.set(sid, { actor, expires: now + age }); saveSessions();
  res.cookie(CURVE_COOKIE, sid, { httpOnly: true, secure: true, sameSite: 'strict', path: '/', maxAge: age });
}

export function curveSessionActor(req): number | undefined {
  if (!req.secure) return;
  const session = curveSessions.get(req.cookies?.[CURVE_COOKIE]);
  return session && session.expires > Date.now() ? session.actor : undefined;
}

/* AUTH CHECK: validate cl_sid when credentials are configured. */
export function isAuthenticated(req) {
  if (!PASSWORD && !process.env.PI_WEB_PASSWORD_HASH) return true;  // No configured credentials: allow access.
  const sid = req?.cookies?.cl_sid;
  if (!sid) return false;
  const exp = sessions.get(sid);
  if (!exp) return false;
  if (Date.now() > exp) { sessions.delete(sid); saveSessions(); return false; }  return true;
}

export function hasOwnerSession(req) {
  return Boolean((PASSWORD || process.env.PI_WEB_PASSWORD_HASH) && req.cookies?.cl_sid && isAuthenticated(req));
}

export function destroySession(req, res) {
  const sid = req.cookies?.cl_sid;
  if (sid) { sessions.delete(sid); saveSessions(); }
  res.clearCookie('cl_sid', { path: '/' });
  res.clearCookie('__Host-pi-view',{secure:true,sameSite:'strict',path:'/'});
}

/* AUTH MIDDLEWARE: currently a pass-through, NOT an authorization boundary.
   Inspect explicit isAuthenticated checks when assessing route access. */
export function requireAuth(_req, _res, next) {
  return next();
}
