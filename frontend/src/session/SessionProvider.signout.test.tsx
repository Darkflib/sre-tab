// @vitest-environment happy-dom
import { act, createElement } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';

import { logout } from '../api/endpoints';
import { releasePushSubscription } from '../pwa/push';
import { SessionProvider } from './SessionProvider';
import { useSession } from './useSession';
import type { SessionValue } from './SessionProvider';

const order: string[] = [];

vi.mock('../api/endpoints', () => ({
  fetchMe: vi.fn(() => new Promise(() => undefined)),
  logout: vi.fn(() => {
    order.push('logout');
    return Promise.resolve();
  }),
  deleteAccount: vi.fn(),
  patchPreferences: vi.fn(),
}));

vi.mock('../pwa/push', () => ({
  releasePushSubscription: vi.fn(() => {
    order.push('release push');
    return Promise.resolve();
  }),
}));

describe('signOut', () => {
  it('lets this device’s push subscription go first, while the session still exists', async () => {
    let session: SessionValue | null = null;
    function Probe() {
      session = useSession();
      return null;
    }
    const host = document.createElement('div');
    const root = createRoot(host);
    await act(async () => {
      root.render(createElement(SessionProvider, null, createElement(Probe)));
      await Promise.resolve();
    });

    await act(async () => {
      await session?.signOut();
    });

    expect(releasePushSubscription).toHaveBeenCalledOnce();
    expect(logout).toHaveBeenCalledOnce();
    // The server half of the release needs the session that logout ends.
    expect(order).toEqual(['release push', 'logout']);
    act(() => {
      root.unmount();
    });
  });
});
