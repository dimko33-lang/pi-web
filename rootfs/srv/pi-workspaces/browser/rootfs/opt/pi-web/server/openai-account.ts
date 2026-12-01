import { Router } from 'express';
import { hasOwnerSession } from './auth.ts';
import { controlOpenAIAccount } from './execution.ts';

export function createOpenAIAccountRouter(isBusy: () => boolean, control = controlOpenAIAccount) {
  const router = Router();
  router.use((req, res, next) => {
    res.set('Cache-Control', 'no-store');
    if (!hasOwnerSession(req)) return res.status(401).json({ error: 'Owner session required.' });
    next();
  });
  router.get('/', async (_req, res) => {
    try {
      const status = await control('status');
      const active = /^Active OpenAI account: (pro|plus)$/.exec(status)?.[1];
      if (!active && status !== 'OpenAI is connected; Plus is not enrolled.') throw new Error();
      res.json({ active: active ?? 'pro', ready: Boolean(active) });
    } catch { res.status(503).json({ error: 'OpenAI account status is unavailable.' }); }
  });
  router.post('/', async (req, res) => {
    if (req.get('origin') !== `${req.protocol}://${req.get('host')}`) {
      return res.status(403).json({ error: 'Invalid origin.' });
    }
    const account = req.body?.account;
    if (account !== 'pro' && account !== 'plus') return res.status(400).json({ error: 'Invalid OpenAI account.' });
    if (isBusy()) return res.status(409).json({ error: 'Wait until the current chat reply finishes.' });
    try {
      await control(account);
      res.json({ ok: true });
    } catch { res.status(503).json({ error: 'Could not switch OpenAI accounts.' }); }
  });
  return router;
}
