import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { deletePushSubscription, savePushSubscription } from '../api/endpoints';

import { enablePush, releasePushSubscription } from './push';

vi.mock('../api/endpoints', () => ({
  savePushSubscription: vi.fn(),
  deletePushSubscription: vi.fn(),
}));

// 65 bytes, 0x04 first: the shape of an uncompressed P-256 point.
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
    getSubscription: vi.fn(() => Promise.resolve(null)),
    subscribe: vi.fn(() => Promise.resolve(subscription)),
  };
  Object.defineProperty(navigator, 'serviceWorker', {
    configurable: true,
    value: { getRegistration: vi.fn(() => Promise.resolve({ pushManager })) },
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.mocked(savePushSubscription).mockReset();
  // Calls left from an earlier test would otherwise satisfy a later assertion.
  vi.mocked(deletePushSubscription).mockReset();
  Reflect.deleteProperty(navigator, 'serviceWorker');
});

describe('enablePush', () => {
  it('keeps the browser subscription once the server has stored it', async () => {
    vi.mocked(savePushSubscription).mockResolvedValue(undefined);

    await enablePush(PUBLIC_KEY, 1);

    expect(savePushSubscription).toHaveBeenCalledOnce();
    expect(subscription.unsubscribe).not.toHaveBeenCalled();
  });

  it('lets the browser subscription go when the server could not store it', async () => {
    const failure = new Error('503');
    vi.mocked(savePushSubscription).mockRejectedValue(failure);

    await expect(enablePush(PUBLIC_KEY, 1)).rejects.toBe(failure);

    // Otherwise the screen, which reads the browser's subscription, says "on".
    expect(subscription.unsubscribe).toHaveBeenCalledOnce();
  });

  it('reports the save failure, not a failure to let go', async () => {
    const failure = new Error('503');
    vi.mocked(savePushSubscription).mockRejectedValue(failure);
    subscription.unsubscribe.mockRejectedValue(new Error('unsubscribe failed'));

    await expect(enablePush(PUBLIC_KEY, 1)).rejects.toBe(failure);
  });
});

describe('releasePushSubscription', () => {
  it('lets this browser’s subscription go and tells the server', async () => {
    const { deletePushSubscription } = await import('../api/endpoints');
    const pushManager = { getSubscription: vi.fn(() => Promise.resolve(subscription)) };
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: { getRegistration: vi.fn(() => Promise.resolve({ pushManager })) },
    });
    vi.mocked(deletePushSubscription).mockResolvedValue(undefined);

    await releasePushSubscription();

    expect(subscription.unsubscribe).toHaveBeenCalledOnce();
    expect(deletePushSubscription).toHaveBeenCalledWith(subscription.endpoint);
  });

  it('never stops a sign-out, whatever fails', async () => {
    const { deletePushSubscription } = await import('../api/endpoints');
    const pushManager = { getSubscription: vi.fn(() => Promise.resolve(subscription)) };
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: { getRegistration: vi.fn(() => Promise.resolve({ pushManager })) },
    });
    vi.mocked(deletePushSubscription).mockRejectedValue(new Error('offline'));

    await expect(releasePushSubscription()).resolves.toBeUndefined();
  });
});

describe('releasePushSubscription when the browser will not let go', () => {
  it('still tells the server, so the digest stops', async () => {
    const { deletePushSubscription } = await import('../api/endpoints');
    const pushManager = { getSubscription: vi.fn(() => Promise.resolve(subscription)) };
    Object.defineProperty(navigator, 'serviceWorker', {
      configurable: true,
      value: { getRegistration: vi.fn(() => Promise.resolve({ pushManager })) },
    });
    subscription.unsubscribe.mockRejectedValue(new Error('browser refused'));
    vi.mocked(deletePushSubscription).mockResolvedValue(undefined);

    await expect(releasePushSubscription()).resolves.toBeUndefined();
    expect(deletePushSubscription).toHaveBeenCalledWith(subscription.endpoint);
  });
});
