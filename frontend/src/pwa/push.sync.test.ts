// @vitest-environment happy-dom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { deletePushSubscription, savePushSubscription } from '../api/endpoints';

import {
  disablePush,
  enablePush,
  PUSH_OWNER_STORAGE_KEY,
  releasePushSubscription,
  syncPushSubscription,
} from './push';

vi.mock('../api/endpoints', () => ({
  savePushSubscription: vi.fn(),
  deletePushSubscription: vi.fn(),
}));

/**
 * The sign-in sync after a session expired without a sign-out. Who the
 * browser's subscription was last stored for decides what a failed sync
 * does: keep it for the same account, let it go for a different one.
 */

const PREVIOUS = 1;
const NEXT = 2;
const PUBLIC_KEY = `BA${'A'.repeat(85)}`;

function fakeSubscription() {
  return {
    endpoint: 'https://fcm.googleapis.com/fcm/send/abc',
    options: { applicationServerKey: null },
    toJSON: () => ({
      endpoint: 'https://fcm.googleapis.com/fcm/send/abc',
      keys: { p256dh: 'p'.repeat(87), auth: 'a'.repeat(22) },
    }),
    unsubscribe: vi.fn(() => Promise.resolve(true)),
  };
}

let subscription: ReturnType<typeof fakeSubscription>;

beforeEach(() => {
  subscription = fakeSubscription();
  vi.stubGlobal('Notification', { permission: 'granted' });
  const pushManager = {
    getSubscription: vi.fn(() => Promise.resolve(subscription)),
    subscribe: vi.fn(() => Promise.resolve(subscription)),
  };
  Object.defineProperty(navigator, 'serviceWorker', {
    configurable: true,
    value: { getRegistration: vi.fn(() => Promise.resolve({ pushManager })) },
  });
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.mocked(savePushSubscription).mockReset();
  vi.mocked(deletePushSubscription).mockReset();
  Reflect.deleteProperty(navigator, 'serviceWorker');
  window.localStorage.clear();
});

function storedFor(owner: number): void {
  window.localStorage.setItem(PUSH_OWNER_STORAGE_KEY, String(owner));
}

describe('syncPushSubscription after a failed save', () => {
  it('keeps the subscription for the account it was stored for', async () => {
    storedFor(PREVIOUS);
    vi.mocked(savePushSubscription).mockRejectedValue(new Error('503'));

    await syncPushSubscription(PREVIOUS);

    // A transient failure must not silently turn notifications off.
    expect(subscription.unsubscribe).not.toHaveBeenCalled();
    expect(window.localStorage.getItem(PUSH_OWNER_STORAGE_KEY)).toBe(String(PREVIOUS));
  });

  it('lets the subscription go when a different account signed in', async () => {
    storedFor(PREVIOUS);
    vi.mocked(savePushSubscription).mockRejectedValue(new Error('503'));

    await syncPushSubscription(NEXT);

    // Otherwise the server row is still PREVIOUS's, and their digest keeps
    // arriving on a device NEXT now holds.
    expect(subscription.unsubscribe).toHaveBeenCalledOnce();
    expect(window.localStorage.getItem(PUSH_OWNER_STORAGE_KEY)).toBeNull();
  });

  it('treats an unknown owner as a handover', async () => {
    vi.mocked(savePushSubscription).mockRejectedValue(new Error('503'));

    await syncPushSubscription(NEXT);

    expect(subscription.unsubscribe).toHaveBeenCalledOnce();
  });

  it('never throws, even when the browser will not let go', async () => {
    storedFor(PREVIOUS);
    vi.mocked(savePushSubscription).mockRejectedValue(new Error('503'));
    subscription.unsubscribe.mockRejectedValue(new Error('browser refused'));

    await expect(syncPushSubscription(NEXT)).resolves.toBeUndefined();
  });
});

describe('two tabs syncing one subscription during a handover', () => {
  it('does not let a stale failure undo the other tab’s successful transfer', async () => {
    storedFor(PREVIOUS);
    let failSecond: (reason: Error) => void = () => undefined;
    vi.mocked(savePushSubscription)
      .mockImplementationOnce(
        () =>
          new Promise<undefined>((_, reject) => {
            failSecond = reject;
          }),
      )
      .mockResolvedValueOnce(undefined);

    // Both start while the record still names PREVIOUS.
    const slow = syncPushSubscription(NEXT);
    await syncPushSubscription(NEXT);
    expect(window.localStorage.getItem(PUSH_OWNER_STORAGE_KEY)).toBe(String(NEXT));

    failSecond(new Error('503'));
    await slow;

    expect(subscription.unsubscribe).not.toHaveBeenCalled();
    expect(window.localStorage.getItem(PUSH_OWNER_STORAGE_KEY)).toBe(String(NEXT));
  });
});

describe('syncPushSubscription after a successful save', () => {
  it('records the new owner, so a later failure for them is kept', async () => {
    storedFor(PREVIOUS);
    vi.mocked(savePushSubscription).mockResolvedValue(undefined);

    await syncPushSubscription(NEXT);

    expect(subscription.unsubscribe).not.toHaveBeenCalled();
    expect(window.localStorage.getItem(PUSH_OWNER_STORAGE_KEY)).toBe(String(NEXT));

    vi.mocked(savePushSubscription).mockRejectedValue(new Error('503'));
    await syncPushSubscription(NEXT);
    expect(subscription.unsubscribe).not.toHaveBeenCalled();
  });
});

describe('the owner record', () => {
  it('is written when notifications are turned on', async () => {
    vi.mocked(savePushSubscription).mockResolvedValue(undefined);

    await enablePush(PUBLIC_KEY, PREVIOUS);

    expect(window.localStorage.getItem(PUSH_OWNER_STORAGE_KEY)).toBe(String(PREVIOUS));
  });

  it('is cleared when notifications are turned off', async () => {
    storedFor(PREVIOUS);
    vi.mocked(deletePushSubscription).mockResolvedValue(undefined);

    await disablePush();

    expect(window.localStorage.getItem(PUSH_OWNER_STORAGE_KEY)).toBeNull();
  });

  it('is cleared on sign-out', async () => {
    storedFor(PREVIOUS);
    vi.mocked(deletePushSubscription).mockResolvedValue(undefined);

    await releasePushSubscription();

    expect(window.localStorage.getItem(PUSH_OWNER_STORAGE_KEY)).toBeNull();
  });
});
