// @vitest-environment happy-dom
import { act, createElement } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { AdminSource, OpmlImportReport, Preferences, User } from '../api/types';
import { slugify } from '../lib/slug';

/**
 * Mounted against a stubbed `fetch`, for the reasons and in the way
 * `ApiTokensSection.test.tsx` gives — including the dynamic import, since
 * the API client captures `fetch` when it is evaluated.
 */

const SOURCE: AdminSource = {
  slug: 'lwn',
  name: 'LWN',
  feed_url: 'https://lwn.net/headlines/newrss',
  website_url: 'https://lwn.net/',
  icon_url: null,
  refresh_minutes: 60,
  enabled: true,
  topics: ['security'],
  last_fetched_at: null,
  last_success_at: null,
  last_error: null,
  consecutive_failures: 0,
  item_count: 12,
  bookmark_count: 1,
};
const LISTING = {
  status: 200,
  body: { sources: [SOURCE], topics: [{ slug: 'security', name: 'Security', enabled: true }] },
};
const REPORT: OpmlImportReport = {
  added: [{ slug: 'new', name: 'New', feed_url: 'https://new.org/feed', topics: [] }],
  skipped: [],
  refused: [{ name: 'Old', feed_url: 'http://old.org/feed', reason: 'not https' }],
  unmatched_labels: ['Misc'],
  dry_run: true,
};

interface Sent {
  method: string;
  path: string;
  body: string;
  contentType: string | null;
}

let replies: { status: number; body: unknown }[] = [];
let sent: Sent[] = [];
let reloads = 0;
let container: HTMLDivElement;
let root: Root;

async function settle(work: () => void = () => undefined): Promise<void> {
  await act(async () => {
    work();
    await new Promise((resolve) => setTimeout(resolve, 5));
  });
}

function click(label: string): void {
  const button = [...container.querySelectorAll('button')].find(
    (candidate) => (candidate.getAttribute('aria-label') ?? candidate.textContent.trim()) === label,
  );
  if (!button) throw new Error(`no button labelled ${label}: ${container.textContent}`);
  button.click();
}

function type(selector: string, value: string): void {
  const input = container.querySelector<HTMLInputElement>(selector);
  const descriptor = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value');
  if (!input || !descriptor?.set) throw new Error(`no input ${selector}`);
  descriptor.set.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
}

async function choose(bytes: Uint8Array<ArrayBuffer>): Promise<void> {
  const input = container.querySelector<HTMLInputElement>('#opml-file');
  if (!input) throw new Error('no file input');
  Object.defineProperty(input, 'files', {
    configurable: true,
    value: [new File([bytes], 'feeds.opml')],
  });
  await settle(() => {
    input.dispatchEvent(new Event('change', { bubbles: true }));
  });
}

async function mount(isAdmin = true): Promise<void> {
  const { AdminFeedsPage } = await import('./AdminFeedsPage');
  const { SessionContext } = await import('../session/SessionProvider');
  const { CatalogueContext } = await import('../catalogue/CatalogueProvider');
  const session = {
    status: 'authenticated' as const,
    user: { id: 1, github_login: 'octocat', is_admin: isAdmin } as User,
    preferences: {} as Preferences,
    error: null,
    reload: () => undefined,
    updatePreferences: () => Promise.resolve(),
    signOut: () => Promise.resolve(),
    removeAccount: () => Promise.resolve(),
  };
  const catalogue = {
    status: 'ready' as const,
    sources: [],
    topics: [],
    sourceBySlug: new Map(),
    topicBySlug: new Map(),
    error: null,
    reload: () => {
      reloads += 1;
    },
  };
  await settle(() => {
    root.render(
      <SessionContext value={session}>
        <CatalogueContext value={catalogue}>
          <MemoryRouter initialEntries={['/settings/feeds']}>
            <Routes>
              <Route path="/settings" element={<p>the settings page</p>} />
              <Route path="/settings/feeds" element={createElement(AdminFeedsPage)} />
            </Routes>
          </MemoryRouter>
        </CatalogueContext>
      </SessionContext>,
    );
  });
}

beforeEach(() => {
  replies = [];
  sent = [];
  reloads = 0;
  container = document.createElement('div');
  document.body.append(container);
  root = createRoot(container);
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.resetModules();
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: Request) => {
      const url = new URL(input.url);
      const bytes = new Uint8Array(await input.arrayBuffer());
      sent.push({
        method: input.method,
        path: url.pathname + url.search,
        body: new TextDecoder('latin1').decode(bytes),
        contentType: input.headers.get('content-type'),
      });
      const next = replies.shift();
      if (!next) throw new Error(`unexpected request: ${input.method} ${input.url}`);
      return new Response(next.status === 204 ? null : JSON.stringify(next.body), {
        status: next.status,
        headers: { 'content-type': 'application/json' },
      });
    }),
  );
});

afterEach(async () => {
  await act(async () => {
    root.unmount();
    await Promise.resolve();
  });
  container.remove();
  vi.unstubAllGlobals();
});

describe('AdminFeedsPage', () => {
  it('sends anyone else back to settings without asking the server', async () => {
    await mount(false);
    expect(container.textContent).toBe('the settings page');
    expect(sent).toEqual([]);
  });

  it('previews an import, then sends the same bytes for real', async () => {
    replies.push(LISTING, { status: 200, body: REPORT });
    await mount();
    // 0xE9 is é in ISO-8859-1 and is not valid UTF-8 on its own.
    await choose(new Uint8Array([0x3c, 0xe9, 0x3e]));

    expect(sent[1]).toEqual({
      method: 'POST',
      path: '/api/v1/admin/opml?dry_run=true',
      body: '<é>',
      contentType: 'application/xml',
    });
    expect(container.textContent).toContain('This adds 1 feed');
    expect(container.textContent).toContain('Old — not https');
    expect(container.textContent).toContain('Misc');
    expect(reloads).toBe(0);

    replies.push({ status: 200, body: { ...REPORT, dry_run: false } }, LISTING);
    await settle(() => {
      click('Import 1 feed');
    });
    expect(sent[2]).toEqual({ ...sent[1], path: '/api/v1/admin/opml?dry_run=false' });
    expect(container.textContent).toContain('Imported 1 feed');
    expect(container.textContent).not.toContain('This adds');
    expect(reloads).toBe(1);
  });

  it('shows why a file was refused', async () => {
    replies.push(LISTING, { status: 422, body: { detail: 'not an OPML file' } });
    await mount();
    await choose(new Uint8Array([0x3c]));
    expect(container.querySelector('[role=alert]')?.textContent).toBe('not an OPML file');
  });

  it('removes a feed only after saying what goes with it', async () => {
    replies.push(LISTING);
    await mount();
    await settle(() => {
      click('Remove LWN');
    });
    expect(container.textContent).toContain('12 stored items and 1 bookmark');
    expect(sent).toHaveLength(1);

    replies.push({ status: 204, body: null }, { status: 200, body: { sources: [], topics: [] } });
    await settle(() => {
      click('Remove permanently');
    });
    expect(sent[1]).toMatchObject({ method: 'DELETE', path: '/api/v1/admin/sources/lwn' });
    expect(container.textContent).toContain('No feeds yet');
  });

  it('keeps the form and its contents when the server refuses', async () => {
    replies.push(LISTING);
    await mount();
    await settle(() => {
      click('Add a feed');
    });
    await settle(() => {
      type('#feed-new-name', 'Cafe News');
      type('#feed-new-feed', 'https://cafe.org/feed');
      type('#feed-new-site', 'https://cafe.org/');
    });
    replies.push({ status: 409, body: { detail: 'already configured' } });
    await settle(() => {
      click('Add feed');
    });
    expect(JSON.parse(sent[1]?.body ?? '')).toMatchObject({ slug: 'cafe-news', name: 'Cafe News' });
    expect(container.textContent).toContain('already configured');
    expect(container.querySelector<HTMLInputElement>('#feed-new-name')?.value).toBe('Cafe News');
  });
});

describe('slugify', () => {
  it.each([
    ['Hacker News', 'hacker-news'],
    ['  C++ & Rust!  ', 'c-rust'],
    ['Café Déjà', 'cafe-deja'],
    ['新聞', ''],
    ['a'.repeat(63) + ' b', 'a'.repeat(63)],
  ])('%s', (name, slug) => {
    expect(slugify(name)).toBe(slug);
  });
});
