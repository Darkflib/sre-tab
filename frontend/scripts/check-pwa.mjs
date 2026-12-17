// Asks Chromium whether the production build is an installable PWA and
// whether its service worker keeps to its rules. Run after `npm run build`:
//
//   node scripts/check-pwa.mjs [dist-dir]
//
// The unit tests in src/pwa/ check the files; this checks what a browser
// makes of them. It serves dist/ the way deploy/Caddyfile does — no-store
// on everything but /assets/, client routes falling back to index.html, a
// miss under /assets/ a real 404 — with /api/ answered by a stand-in that
// returns 401, as the real API does to a signed-out visitor.
//
// Exits non-zero, naming every failed check, if anything is wrong.
import { createReadStream, existsSync, statSync } from 'node:fs';
import { createServer } from 'node:http';
import { createRequire } from 'node:module';
import { extname, join, normalize, resolve, sep } from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const DIST = resolve(process.argv[2] ?? new URL('../dist', import.meta.url).pathname);
if (!existsSync(join(DIST, 'index.html'))) {
  console.error(`No build at ${DIST}. Run npm run build first.`);
  process.exit(2);
}

const TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.map': 'application/json',
};

function fileFor(pathname) {
  const candidate = normalize(join(DIST, decodeURIComponent(pathname)));
  if (!candidate.startsWith(DIST + sep)) return null;
  return existsSync(candidate) && statSync(candidate).isFile() ? candidate : null;
}

const apiHits = [];
const server = createServer((req, res) => {
  const { pathname } = new URL(req.url, 'http://localhost');
  if (pathname.startsWith('/api/')) {
    apiHits.push(pathname);
    res.writeHead(401, { 'content-type': 'application/json', 'cache-control': 'no-store' });
    res.end(JSON.stringify({ detail: 'Not authenticated' }));
    return;
  }
  const immutable = pathname.startsWith('/assets/');
  const file = fileFor(pathname) ?? (immutable ? null : join(DIST, 'index.html'));
  if (!file) {
    res.writeHead(404, { 'content-type': 'text/plain' });
    res.end('not found');
    return;
  }
  res.writeHead(200, {
    'content-type': TYPES[extname(file)] ?? 'application/octet-stream',
    'cache-control': immutable ? 'public, max-age=31536000, immutable' : 'no-store',
    'x-content-type-options': 'nosniff',
  });
  createReadStream(file).pipe(res);
});
await new Promise((ready) => server.listen(0, '127.0.0.1', ready));
// localhost, not 127.0.0.1, in the page URL: both are secure contexts, but
// only the name is guaranteed to be treated as one for installability.
const BASE = `http://localhost:${server.address().port}`;

const failures = [];
const check = (ok, message) => {
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${message}`);
  if (!ok) failures.push(message);
};

const browser = await chromium.launch();
try {
  const context = await browser.newContext();
  const page = await context.newPage();
  const cdp = await context.newCDPSession(page);

  await page.goto(`${BASE}/feed`, { waitUntil: 'load' });
  // `ready` never settles if install fails (precache refuses a broken
  // build), and page.evaluate has no deadline of its own, so give it one.
  // Without a worker nothing after this means anything: stop here.
  const scriptURL = await page.evaluate(
    (ms) =>
      Promise.race([
        navigator.serviceWorker.ready.then((registration) => registration.active?.scriptURL ?? null),
        new Promise((settle) => setTimeout(() => settle(null), ms)),
      ]),
    15000,
  );
  check(/\/sw\.js\?v=[^&]+$/.test(scriptURL ?? ''), `service worker active at a versioned URL (${scriptURL})`);
  if (!scriptURL) throw new Error('no service worker became active within 15s; later checks would be meaningless');

  // Page.getInstallabilityErrors is deliberately not used: in current
  // Chromium it returns [] for a page with no manifest at all, so it cannot
  // fail. These ask instead what the browser made of the manifest, and
  // decode every icon it names in the page.
  const { errors: manifestErrors, url: manifestUrl, manifest: parsed } = await cdp.send('Page.getAppManifest');
  check(Boolean(manifestUrl), `manifest found (${manifestUrl || 'none'})`);
  check(manifestErrors.length === 0, `manifest parses cleanly ${JSON.stringify(manifestErrors)}`);
  check(Boolean(parsed?.name), `browser read a name (${parsed?.name})`);
  check(parsed?.display === 'kStandalone', `browser read display standalone (${parsed?.display})`);
  check(parsed?.startUrl === `${BASE}/feed`, `browser read start_url /feed (${parsed?.startUrl})`);
  check(parsed?.scope === `${BASE}/`, `browser read scope / (${parsed?.scope})`);

  const icons = (parsed?.icons ?? []).filter((icon) => icon.type === 'image/png');
  const decoded = await page.evaluate(async (list) => {
    const out = [];
    for (const icon of list) {
      try {
        const response = await fetch(icon.url, { cache: 'no-store' });
        const bitmap = await createImageBitmap(await response.blob());
        out.push({ ...icon, status: response.status, actual: `${bitmap.width}x${bitmap.height}` });
      } catch (error) {
        out.push({ ...icon, status: 0, actual: String(error) });
      }
    }
    return out;
  }, icons);
  check(decoded.length > 0, `manifest names PNG icons (${decoded.length})`);
  for (const icon of decoded) {
    check(icon.status === 200 && icon.actual === icon.sizes, `${new URL(icon.url).pathname} decodes at ${icon.sizes} (${icon.actual})`);
  }
  const edges = decoded.filter((icon) => icon.actual === icon.sizes).map((icon) => Number(icon.sizes.split('x')[0]));
  check(edges.includes(192) && edges.includes(512), 'a working 192px and 512px icon, as Android requires');
  const raw = JSON.parse((await cdp.send('Page.getAppManifest')).data || '{}');
  check(
    (raw.icons ?? []).some((icon) => (icon.purpose ?? '').split(/\s+/).includes('maskable')),
    'a maskable icon is declared',
  );

  // Second load: now controlled, so this is where the worker's routing shows.
  const seen = [];
  page.on('response', (response) => seen.push(response));
  await page.reload({ waitUntil: 'networkidle' });
  check(await page.evaluate(() => navigator.serviceWorker.controller !== null), 'page is controlled after reload');

  const api = seen.filter((r) => new URL(r.url()).pathname.startsWith('/api/'));
  const assets = seen.filter((r) => new URL(r.url()).pathname.startsWith('/assets/'));
  // Both lists must be non-empty, or the checks below pass on nothing.
  check(api.length > 0, `the app called the API (${api.length} responses)`);
  check(
    api.every((r) => !r.fromServiceWorker()),
    'no API response came through the service worker',
  );
  check(assets.length > 0, `the app loaded assets (${assets.length} responses)`);
  check(
    assets.every((r) => r.fromServiceWorker()),
    'every asset was served by the service worker',
  );

  const apiBefore = apiHits.length;
  await context.setOffline(true);
  const offline = await page.goto(`${BASE}/settings`, { waitUntil: 'load' }).catch((error) => error);
  check(!(offline instanceof Error) && offline?.ok(), 'an offline navigation is answered from the cache');
  await page.waitForFunction(() => (document.getElementById('root')?.childElementCount ?? 0) > 0, null, {
    timeout: 5000,
  }).then(
    () => check(true, 'the app renders offline'),
    () => check(false, 'the app renders offline'),
  );
  check(apiHits.length === apiBefore, 'nothing reached the API while offline');
  await context.setOffline(false);
} finally {
  await browser.close();
  server.close();
}

if (failures.length > 0) {
  console.error(`\n${failures.length} PWA check(s) failed.`);
  process.exit(1);
}
console.log('\nAll PWA checks passed.');
