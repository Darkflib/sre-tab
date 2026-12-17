/*
 * Service worker. Served verbatim from frontend/public, at /sw.js, with
 * Cache-Control: no-store from the Caddy catch-all, so the browser always
 * checks it for a new version.
 *
 * What it does, and the line it does not cross:
 *
 * - Page navigations go to the network first. The cached copy of the
 *   document is used only when the network fails. Caddy serves index.html
 *   no-store so that a deployment is seen the moment it lands; a
 *   cache-first shell would undo that, and this one cannot.
 * - /assets/* is content-hashed and immutable, so it is served from the
 *   cache once seen. Install precaches the document and every /assets/
 *   file it names, so the app starts offline from the first launch after
 *   install, not the second. theme-init.js is network-first like the
 *   document, for the same reason it is no-store.
 * - /api/ and /docs are never touched: no respondWith, no cache. API
 *   responses are per-user and authenticated, the OAuth login and callback
 *   are top-level navigations under /api/, and anything cached here would
 *   outlive a sign-out on a shared device.
 * - Cross-origin requests (article images) are never touched either.
 *
 * The cache name carries the build id from the registration URL
 * (/sw.js?v=<id>, see src/pwa/register.ts), so every deployment installs a
 * new worker and the old cache is dropped on activation. skipWaiting is
 * safe because nothing here can serve a stale document while the network
 * answers.
 *
 * Kill switch: replace this file with one whose install handler calls
 * self.registration.unregister(). Browsers fetch it on every navigation.
 */
'use strict';

const BUILD = new URL(self.location.href).searchParams.get('v') || 'dev';
const CACHE = 'sre-tab-' + BUILD;
const SHELL = '/index.html';
// Not content-hashed, so treated like the document: network first.
const UNHASHED = new Set(['/theme-init.js']);
// The bundle is referenced from index.html as src="/assets/..." and
// href="/assets/...". Nothing else is fetched to start the app.
const ASSET_REF = /(?:src|href)="(\/assets\/[^"?#]+)"/g;

function bypass(url) {
  return (
    url.origin !== self.location.origin ||
    url.pathname.startsWith('/api/') ||
    url.pathname === '/api' ||
    url.pathname === '/docs' ||
    url.pathname === '/sw.js'
  );
}

// Only a plain, complete, same-origin 200 is worth keeping. An opaque or
// redirected response, or a 206 from a range request, is not.
function cacheable(response) {
  return response.ok && response.status === 200 && response.type === 'basic' && !response.redirected;
}

// A direct navigation to /manifest.json is still a navigation; it must not
// be filed as the document.
function isHtml(response) {
  return (response.headers.get('content-type') || '').toLowerCase().startsWith('text/html');
}

// Fails the install, rather than installing a worker that cannot start
// the app offline, if any piece is missing. The browser tries again on the
// next navigation; until then pages are simply uncontrolled.
async function precache() {
  const cache = await caches.open(CACHE);
  const response = await fetch(SHELL, { cache: 'no-store' });
  if (!cacheable(response)) throw new Error('shell fetch failed: ' + response.status);
  const html = await response.clone().text();
  const assets = Array.from(new Set(Array.from(html.matchAll(ASSET_REF), (match) => match[1])));
  if (assets.length === 0) throw new Error('shell names no /assets/ files');
  await cache.addAll(assets.concat(Array.from(UNHASHED)));
  await cache.put(SHELL, response);
}

self.addEventListener('install', (event) => {
  event.waitUntil(precache().then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((key) => key.startsWith('sre-tab-') && key !== CACHE).map((key) => caches.delete(key))),
      )
      .then(() => self.clients.claim()),
  );
});

// `key` is where the response is filed: every client-side route returns
// the same document, so all navigations share the one SHELL entry. An
// error page is never kept in place of a good copy.
// Keeping a copy is best effort. A full or evicted store must never cost
// the reader a response the network has already given us.
async function keep(cache, key, response) {
  try {
    await cache.put(key, response);
  } catch {
    // Nothing to do: the next good response tries again.
  }
}

async function networkFirst(request, key) {
  const cache = await caches.open(CACHE);
  let response;
  try {
    response = await fetch(request);
  } catch (error) {
    const fallback = await cache.match(key);
    if (fallback) return fallback;
    throw error;
  }
  if (cacheable(response) && (key !== SHELL || isHtml(response))) await keep(cache, key, response.clone());
  return response;
}

async function asset(request) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(request);
  if (hit) return hit;
  const response = await fetch(request);
  if (cacheable(response)) await keep(cache, request, response.clone());
  return response;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (bypass(url)) return;

  if (request.mode === 'navigate') {
    event.respondWith(networkFirst(request, SHELL));
  } else if (url.pathname.startsWith('/assets/')) {
    event.respondWith(asset(request));
  } else if (UNHASHED.has(url.pathname)) {
    event.respondWith(networkFirst(request, url.pathname));
  }
  // Anything else (the manifest, icons) goes to the network untouched,
  // exactly as it would with no worker installed.
});

// --- Notifications --------------------------------------------------------
//
// The server sends a digest — "7 new items, newest: …" — never one per
// item (app/push/digest.py). Subscribing with `userVisibleOnly: true` is a
// promise to show something for every push, and a browser that sees the
// promise broken may revoke permission, so a push with no usable payload
// still shows a notification rather than nothing.

const NOTIFY_FALLBACK = '/feed';

// Only ever a path on this origin. A payload is encrypted to this browser
// and signed by our server, but where a tap goes is still checked here: a
// notification that could open an arbitrary URL is a phishing primitive
// one leaked key away.
function sameOriginPath(raw) {
  if (typeof raw !== 'string' || raw === '') return NOTIFY_FALLBACK;
  try {
    const url = new URL(raw, self.location.origin);
    return url.origin === self.location.origin ? url.pathname + url.search + url.hash : NOTIFY_FALLBACK;
  } catch {
    return NOTIFY_FALLBACK;
  }
}

function text(value, fallback) {
  return typeof value === 'string' && value !== '' ? value : fallback;
}

self.addEventListener('push', (event) => {
  let message = {};
  try {
    message = (event.data && event.data.json()) || {};
  } catch {
    message = {};
  }
  event.waitUntil(
    self.registration.showNotification(text(message.title, 'Dev News'), {
      body: text(message.body, 'There is something new in your feed.'),
      // One tag per kind: a newer digest replaces an unread older one
      // rather than stacking beside it.
      tag: text(message.tag, 'digest'),
      icon: '/icons/icon-192.png',
      data: { url: sameOriginPath(message.url) },
    }),
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const target = new URL(sameOriginPath(event.notification.data && event.notification.data.url), self.location.origin)
    .href;
  event.waitUntil(
    (async () => {
      const windows = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
      const open = windows.find((client) => new URL(client.url).origin === self.location.origin);
      if (!open) {
        await self.clients.openWindow(target);
        return;
      }
      // Focus first: it has to happen inside the click's activation window.
      const focused = await open.focus();
      if (new URL(focused.url).href !== target) {
        try {
          await focused.navigate(target);
        } catch {
          // An uncontrolled page refuses navigate(); focusing it is enough.
        }
      }
    })(),
  );
});
