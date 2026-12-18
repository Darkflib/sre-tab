import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';

import { beforeEach, describe, expect, it } from 'vitest';

/**
 * Runs the real public/sw.js — not a copy of its logic — in a `vm` context
 * with hand-made stand-ins for the worker globals it touches. The rules that
 * matter most are negative (never answer for /api/, never cache a JSON
 * document as the shell), and a negative rule is the one a refactor breaks
 * without anything else noticing.
 */

const SOURCE = readFileSync(fileURLToPath(new URL('../../public/sw.js', import.meta.url)), 'utf8');
const ORIGIN = 'https://news.example';

interface FakeResponse {
  ok: boolean;
  status: number;
  type: string;
  redirected: boolean;
  headers: Headers;
  body: string;
  clone: () => FakeResponse;
  text: () => Promise<string>;
}

function response(body: string, init: { status?: number; type?: string; contentType?: string } = {}): FakeResponse {
  const status = init.status ?? 200;
  const self: FakeResponse = {
    ok: status >= 200 && status < 300,
    status,
    type: init.type ?? 'basic',
    redirected: false,
    headers: new Headers({ 'content-type': init.contentType ?? 'text/html; charset=utf-8' }),
    body,
    clone: () => response(body, init),
    text: () => Promise.resolve(body),
  };
  return self;
}

type Handler = (event: unknown) => void;
type Responder = (url: string) => FakeResponse | Promise<FakeResponse>;

interface Worker {
  handlers: Map<string, Handler>;
  stores: Map<string, Map<string, FakeResponse>>;
  fetched: string[];
  setNetwork: (responder: Responder) => void;
  /** Makes every cache write reject, as a full or evicted store does. */
  failWrites: () => void;
  skipWaitingCalled: () => boolean;
  /** Every `showNotification` call, as `[title, options]`. */
  shown: [string, Record<string, unknown>][];
  /** Windows `clients.matchAll` reports; mutate to set up a scenario. */
  windows: FakeWindow[];
  opened: string[];
}

interface FakeWindow {
  url: string;
  focused: boolean;
  navigatedTo: string | null;
  refusesNavigate?: boolean;
}

const keyOf = (input: unknown): string => {
  const raw = typeof input === 'string' ? input : (input as { url: string }).url;
  return new URL(raw, ORIGIN).href;
};

function boot(build = '1.1.0+abc1234'): Worker {
  const handlers = new Map<string, Handler>();
  const stores = new Map<string, Map<string, FakeResponse>>();
  const fetched: string[] = [];
  let responder: Responder = () => {
    throw new TypeError('offline');
  };
  let skipped = false;
  let writesFail = false;
  const shown: [string, Record<string, unknown>][] = [];
  const windows: FakeWindow[] = [];
  const opened: string[] = [];

  const open = (name: string) => {
    let store = stores.get(name);
    if (!store) {
      store = new Map();
      stores.set(name, store);
    }
    const s = store;
    return {
      match: (request: unknown) => Promise.resolve(s.get(keyOf(request))),
      put: (request: unknown, value: FakeResponse) => {
        if (writesFail) return Promise.reject(new Error('QuotaExceededError'));
        s.set(keyOf(request), value);
        return Promise.resolve();
      },
      addAll: async (urls: string[]) => {
        for (const url of urls) {
          const value = await doFetch(url);
          if (!value.ok) throw new TypeError(`addAll: ${url} ${String(value.status)}`);
          s.set(keyOf(url), value);
        }
      },
    };
  };

  const doFetch = async (input: unknown): Promise<FakeResponse> => {
    const url = keyOf(input);
    fetched.push(url);
    return responder(url);
  };

  const context = {
    URL,
    Set,
    Array,
    Promise,
    Error,
    TypeError,
    Request: class {
      url: string;
      constructor(url: string) {
        this.url = keyOf(url);
      }
    },
    fetch: doFetch,
    caches: {
      open: (name: string) => Promise.resolve(open(name)),
      keys: () => Promise.resolve([...stores.keys()]),
      delete: (name: string) => Promise.resolve(stores.delete(name)),
    },
    self: {
      location: { href: `${ORIGIN}/sw.js?v=${encodeURIComponent(build)}`, origin: ORIGIN },
      addEventListener: (type: string, handler: Handler) => handlers.set(type, handler),
      skipWaiting: () => {
        skipped = true;
        return Promise.resolve();
      },
      registration: {
        showNotification: (title: string, options: Record<string, unknown>) => {
          shown.push([title, options]);
          return Promise.resolve();
        },
      },
      clients: {
        claim: () => Promise.resolve(),
        matchAll: () =>
          Promise.resolve(
            windows.map((win) => ({
              url: win.url,
              focus: () => {
                win.focused = true;
                return Promise.resolve({
                  url: win.url,
                  navigate: (target: string) => {
                    if (win.refusesNavigate) return Promise.reject(new TypeError('uncontrolled'));
                    win.navigatedTo = target;
                    return Promise.resolve();
                  },
                });
              },
            })),
          ),
        openWindow: (target: string) => {
          opened.push(target);
          return Promise.resolve(null);
        },
      },
    },
  };
  vm.runInNewContext(SOURCE, context);

  return {
    handlers,
    stores,
    fetched,
    setNetwork: (next) => {
      responder = next;
    },
    failWrites: () => {
      writesFail = true;
    },
    skipWaitingCalled: () => skipped,
    shown,
    windows,
    opened,
  };
}

/** Dispatches a fetch event; resolves to the response, or `null` if the worker stood aside. */
async function dispatch(
  worker: Worker,
  path: string,
  { method = 'GET', mode = 'no-cors' }: { method?: string; mode?: string } = {},
): Promise<FakeResponse | null> {
  // A holder rather than a bare `let`: TypeScript cannot see the callback
  // assign it, and narrows a bare variable to its initial `null`.
  const answered: { value: Promise<FakeResponse> | null } = { value: null };
  const url = path.startsWith('http') ? path : `${ORIGIN}${path}`;
  worker.handlers.get('fetch')?.({
    request: { url, method, mode },
    respondWith: (value: Promise<FakeResponse>) => {
      answered.value = value;
    },
  });
  return answered.value ? await answered.value : null;
}

async function lifecycle(worker: Worker, type: 'install' | 'activate'): Promise<void> {
  let pending: Promise<unknown> = Promise.resolve();
  worker.handlers.get(type)?.({
    waitUntil: (value: Promise<unknown>) => {
      pending = value;
    },
  });
  await pending;
}

const SHELL_HTML =
  '<!doctype html><script src="/theme-init.js"></script>' +
  '<script type="module" crossorigin src="/assets/index-AAA.js"></script>' +
  '<link rel="stylesheet" crossorigin href="/assets/index-BBB.css">';

const CACHE = 'sre-tab-1.1.0+abc1234';

describe('sw.js', () => {
  let worker: Worker;

  beforeEach(() => {
    worker = boot();
  });

  it.each([
    ['an API read', '/api/v1/me', {}],
    ['the OAuth login navigation', '/api/v1/auth/login', { mode: 'navigate' }],
    ['the OAuth callback navigation', '/api/v1/auth/callback?code=x&state=y', { mode: 'navigate' }],
    ['the API docs', '/docs', { mode: 'navigate' }],
    ['the worker script itself', '/sw.js?v=2', {}],
    ['a cross-origin article image', 'https://cdn.example/a.png', {}],
    ['a write', '/feed', { method: 'POST', mode: 'navigate' }],
  ])('stands aside for %s', async (_label, path, init) => {
    worker.setNetwork(() => response('network'));
    expect(await dispatch(worker, path, init)).toBeNull();
    expect(worker.stores.size).toBe(0);
  });

  it('serves a navigation from the network and files it as the shell', async () => {
    worker.setNetwork(() => response(SHELL_HTML));
    const served = await dispatch(worker, '/bookmarks', { mode: 'navigate' });
    expect(served?.body).toBe(SHELL_HTML);
    expect(worker.stores.get(CACHE)?.get(`${ORIGIN}/index.html`)?.body).toBe(SHELL_HTML);
  });

  it('does not file a non-HTML navigation as the shell', async () => {
    worker.setNetwork(() => response('{}', { contentType: 'application/json' }));
    await dispatch(worker, '/manifest.json', { mode: 'navigate' });
    expect(worker.stores.get(CACHE)?.has(`${ORIGIN}/index.html`)).toBe(false);
  });

  it('does not replace a good shell with an error page', async () => {
    worker.setNetwork(() => response(SHELL_HTML));
    await dispatch(worker, '/feed', { mode: 'navigate' });
    worker.setNetwork(() => response('bad gateway', { status: 502 }));
    const served = await dispatch(worker, '/feed', { mode: 'navigate' });
    expect(served?.status).toBe(502);
    expect(worker.stores.get(CACHE)?.get(`${ORIGIN}/index.html`)?.body).toBe(SHELL_HTML);
  });

  it('falls back to the cached shell for any route when the network is gone', async () => {
    worker.setNetwork(() => response(SHELL_HTML));
    await dispatch(worker, '/feed', { mode: 'navigate' });
    worker.setNetwork(() => {
      throw new TypeError('offline');
    });
    const served = await dispatch(worker, '/settings', { mode: 'navigate' });
    expect(served?.body).toBe(SHELL_HTML);
  });

  it('still serves a good network response when the cache cannot be written', async () => {
    worker.setNetwork(() => response(SHELL_HTML));
    await dispatch(worker, '/feed', { mode: 'navigate' });
    worker.setNetwork(() => response('<!doctype html>new'));
    worker.failWrites();
    expect((await dispatch(worker, '/feed', { mode: 'navigate' }))?.body).toBe('<!doctype html>new');
    worker.setNetwork(() => response('js', { contentType: 'text/javascript' }));
    expect((await dispatch(worker, '/assets/index-ZZZ.js'))?.body).toBe('js');
  });

  it('serves a seen asset from the cache without asking the network', async () => {
    worker.setNetwork(() => response('js', { contentType: 'text/javascript' }));
    await dispatch(worker, '/assets/index-AAA.js');
    const before = worker.fetched.length;
    const served = await dispatch(worker, '/assets/index-AAA.js');
    expect(served?.body).toBe('js');
    expect(worker.fetched.length).toBe(before);
  });

  it('leaves the manifest and icons to the network', async () => {
    worker.setNetwork(() => response('x'));
    expect(await dispatch(worker, '/manifest.json')).toBeNull();
    expect(await dispatch(worker, '/icons/icon-192.png')).toBeNull();
  });

  it('precaches the shell, every asset it names, and theme-init.js on install', async () => {
    worker.setNetwork((url) => response(url.endsWith('/index.html') ? SHELL_HTML : 'body'));
    await lifecycle(worker, 'install');
    expect([...(worker.stores.get(CACHE)?.keys() ?? [])].sort()).toEqual(
      [
        `${ORIGIN}/assets/index-AAA.js`,
        `${ORIGIN}/assets/index-BBB.css`,
        `${ORIGIN}/index.html`,
        `${ORIGIN}/theme-init.js`,
      ].sort(),
    );
    expect(worker.skipWaitingCalled()).toBe(true);
  });

  it('refuses to install from a shell that names no assets', async () => {
    worker.setNetwork(() => response('<!doctype html><p>maintenance</p>'));
    await expect(lifecycle(worker, 'install')).rejects.toThrow(/no \/assets\//);
    expect(worker.skipWaitingCalled()).toBe(false);
  });

  it('refuses to install when an asset is missing', async () => {
    worker.setNetwork((url) =>
      url.endsWith('/index.html') ? response(SHELL_HTML) : response('gone', { status: 404 }),
    );
    await expect(lifecycle(worker, 'install')).rejects.toThrow();
    expect(worker.skipWaitingCalled()).toBe(false);
  });

  it("drops earlier builds' caches on activation and leaves anyone else's", async () => {
    worker.stores.set('sre-tab-1.0.0', new Map());
    worker.stores.set('someone-else', new Map());
    worker.stores.set(CACHE, new Map());
    await lifecycle(worker, 'activate');
    expect([...worker.stores.keys()].sort()).toEqual([CACHE, 'someone-else'].sort());
  });
});

/** Dispatches a push carrying `payload` (or no data at all) and waits on it. */
async function push(worker: Worker, payload: unknown): Promise<void> {
  let pending: Promise<unknown> = Promise.resolve();
  const data =
    payload === undefined
      ? null
      : {
          json: () => {
            if (typeof payload === 'string') return JSON.parse(payload) as unknown;
            return payload;
          },
        };
  worker.handlers.get('push')?.({
    data,
    waitUntil: (value: Promise<unknown>) => {
      pending = value;
    },
  });
  await pending;
}

async function click(worker: Worker, url: unknown): Promise<{ closed: boolean }> {
  const state = { closed: false };
  let pending: Promise<unknown> = Promise.resolve();
  worker.handlers.get('notificationclick')?.({
    notification: {
      data: { url },
      close: () => {
        state.closed = true;
      },
    },
    waitUntil: (value: Promise<unknown>) => {
      pending = value;
    },
  });
  await pending;
  return state;
}

describe('sw.js notifications', () => {
  let worker: Worker;

  beforeEach(() => {
    worker = boot();
  });

  it('shows the digest the server sent', async () => {
    await push(worker, { title: 'Dev News', body: '3 new items', url: '/feed', tag: 'digest' });
    expect(worker.shown).toEqual([
      ['Dev News', { body: '3 new items', tag: 'digest', icon: '/icons/icon-192.png', data: { url: '/feed' } }],
    ]);
  });

  it.each([
    ['no data at all', undefined],
    ['data that is not JSON', '{not json'],
    ['JSON of the wrong shape', [1, 2, 3]],
  ])('still shows something for %s, as userVisibleOnly promises', async (_label, payload) => {
    await push(worker, payload);
    expect(worker.shown).toHaveLength(1);
    const [title, options] = worker.shown[0];
    expect(title).toBe('Dev News');
    expect(options.data).toEqual({ url: '/feed' });
  });

  it.each([
    ['another origin', 'https://phish.example/login'],
    ['a protocol-relative URL', '//phish.example/login'],
    ['a javascript: URL', 'javascript:alert(1)'],
    ['a non-string', { href: '/x' }],
  ])('never lets a payload point a tap at %s', async (_label, url) => {
    await push(worker, { body: 'x', url });
    expect(worker.shown[0][1].data).toEqual({ url: '/feed' });
  });

  it('keeps a same-origin path with its query', async () => {
    await push(worker, { body: 'x', url: '/feed?read_state=unread' });
    expect(worker.shown[0][1].data).toEqual({ url: '/feed?read_state=unread' });
  });

  it('opens the app on a tap when no window is open', async () => {
    const state = await click(worker, '/feed');
    expect(state.closed).toBe(true);
    expect(worker.opened).toEqual([`${ORIGIN}/feed`]);
  });

  it('focuses an open window and takes it to the feed instead of opening another', async () => {
    worker.windows.push({ url: `${ORIGIN}/settings`, focused: false, navigatedTo: null });
    await click(worker, '/feed');
    expect(worker.opened).toEqual([]);
    expect(worker.windows[0].focused).toBe(true);
    expect(worker.windows[0].navigatedTo).toBe(`${ORIGIN}/feed`);
  });

  it('settles for focus when the window refuses to navigate', async () => {
    worker.windows.push({ url: `${ORIGIN}/settings`, focused: false, navigatedTo: null, refusesNavigate: true });
    await expect(click(worker, '/feed')).resolves.toEqual({ closed: true });
    expect(worker.windows[0].focused).toBe(true);
  });

  it('ignores windows on other origins', async () => {
    worker.windows.push({ url: 'https://elsewhere.example/', focused: false, navigatedTo: null });
    await click(worker, '/feed');
    expect(worker.windows[0].focused).toBe(false);
    expect(worker.opened).toEqual([`${ORIGIN}/feed`]);
  });

  it('re-checks the origin on a tap, whatever the notification carried', async () => {
    await click(worker, 'https://phish.example/');
    expect(worker.opened).toEqual([`${ORIGIN}/feed`]);
  });
});
