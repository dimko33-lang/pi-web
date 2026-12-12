// Trusted Playwright driver. This container sees the preview's loopback, not /project.
import { createRequire } from 'node:module';
const require = createRequire('/opt/editor-runtime/package.json');
const { chromium } = require('playwright-core');
const origin = 'http://127.0.0.1:5080';

export async function screenshot({ path, width, height, steps, session, password }, { executablePath, base = origin } = {}) {
  const authorized = url => new URL(url).origin === base;
  const target = new URL(path, base);
  if (!authorized(target)) throw new Error('Preview path must stay inside the test site.');
  const browser = await chromium.launch({ headless: true, executablePath, timeout: 10000 });
  try {
    const context = await browser.newContext({ viewport: { width, height }, serviceWorkers: 'block', acceptDownloads: false });
    if (session) {
      if (path !== '/' || steps.length || password) throw Error('Published view is read only');
      await context.addCookies([{ name:'curvelab_editor_session', value:session, url:base+'/', httpOnly:true, sameSite:'Strict' }]);
    } else if (password) {
      // Private disposable instance. Login in the API context, never in the page URL.
      let linked = false;
      for (let i=0; i<20 && !linked; i++) {
        try {
          const response = await context.request.get(base+'/', {params:{key:password}, maxRedirects:0, timeout:1000});
          linked = response.status() === 303 && response.headers().location === '/';
        } catch { /* wait for npm start */ }
        if (!linked) await new Promise(resolve => setTimeout(resolve,300));
      }
      if (!linked) throw Error('Workspace editor login failed');
    }
    await context.route('**/*', route => {
      const req = route.request(), url = new URL(req.url());
      if (url.origin !== base) return route.abort();
      if (session && (req.method() !== 'GET' || req.redirectedFrom() ||
          !(['/', '/presence.js', '/api/scene'].includes(url.pathname) || url.pathname.startsWith('/editor/')))) return route.abort();
      return route.continue();
    });
    await context.routeWebSocket('**/*', route => !session && authorized(route.url().replace(/^ws:/, 'http:')) ? route.connectToServer() : route.close());
    const page = await context.newPage();
    page.setDefaultTimeout(4500);
    context.on('page', popup => { if (popup !== page) void popup.close().catch(() => {}); });
    let status;
    for (let i = 0; i < 12; i++) {
      try {
        const response = await page.goto(target.href, { waitUntil: 'domcontentloaded', timeout: 1200 });
        status = response?.status();
        if (response?.ok()) break;
      } catch { status = undefined; }
      await new Promise(resolve => setTimeout(resolve, 300));
    }
    if (!status || status < 200 || status >= 300) {
      throw new Error(`Preview navigation failed. Probe ${base}/ (requested relative path; HTTP ${status ?? 'no response'})`);
    }
    if (session) await page.locator('#canvas').waitFor({state:'visible'});
    for (const [index, step] of steps.entries()) {
      try {
        if (step.click) await page.locator(step.click).click();
        else if (step.fill) await page.locator(step.fill).fill(step.text);
        else await page.locator(step.waitFor).waitFor({ state: 'visible' });
      } catch { throw new Error(`Preview interaction ${index + 1} could not be completed. Check the selector and page state.`); }
      if (!authorized(page.url())) throw new Error('Preview navigation left the isolated site.');
    }
    if (!authorized(page.url())) throw new Error('Preview navigation left the isolated site.');
    const image = await page.screenshot({ type: 'jpeg', quality: 85, animations: 'disabled', timeout: 6500 });
    if (image.length > 720000) throw new Error('Preview image is too large; use a smaller viewport.');
    return image;
  } finally { await browser.close(); }
}

if (process.argv[1] === '/capture/preview.mjs') {
  try {
    let input = '';
    for await (const chunk of process.stdin) {
      input += chunk;
      if (input.length > 15000) throw new Error('Preview input is too large.');
    }
    process.stdout.write(await screenshot(JSON.parse(input)));
  } catch (error) {
    process.stderr.write(String(error.message).split('\n')[0].slice(0, 240));
    process.exitCode = 1;
  }
}
