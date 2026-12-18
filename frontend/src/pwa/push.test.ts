import { describe, expect, it } from 'vitest';

import { applicationServerKey, classifySupport, subscriptionBody, type PushEnvironment } from './push';

const FULL: PushEnvironment = {
  hasServiceWorker: true,
  hasPushManager: true,
  hasNotification: true,
  isIos: false,
  isStandalone: false,
};

describe('classifySupport', () => {
  it('is supported when every API is present', () => {
    expect(classifySupport(FULL)).toBe('supported');
  });

  it('tells an iPhone in Safari to install first, not that it cannot', () => {
    // Safari hides PushManager from a page not opened from the Home Screen.
    expect(classifySupport({ ...FULL, hasPushManager: false, isIos: true })).toBe('install-first');
  });

  it('is supported on an installed iPhone', () => {
    expect(classifySupport({ ...FULL, isIos: true, isStandalone: true })).toBe('supported');
  });

  it('is unsupported on an installed iPhone too old to have push', () => {
    expect(classifySupport({ ...FULL, hasPushManager: false, isIos: true, isStandalone: true })).toBe(
      'unsupported',
    );
  });

  it('is unsupported elsewhere when an API is missing', () => {
    expect(classifySupport({ ...FULL, hasNotification: false })).toBe('unsupported');
    expect(classifySupport({ ...FULL, hasServiceWorker: false })).toBe('unsupported');
  });
});

describe('applicationServerKey', () => {
  it('decodes unpadded base64url, including the URL-safe characters', () => {
    // 0xfb 0xff 0xbf encodes as "-_-_" in base64url and "+/+/" in base64.
    expect([...applicationServerKey('-_-_')]).toEqual([0xfb, 0xff, 0xbf]);
  });

  it('decodes a 65-byte P-256 point', () => {
    const point = new Uint8Array(65);
    point[0] = 4;
    point[64] = 255;
    const encoded = btoa(String.fromCharCode(...point))
      .replace(/\+/g, '-')
      .replace(/\//g, '_')
      .replace(/=+$/, '');
    expect([...applicationServerKey(encoded)]).toEqual([...point]);
  });
});

describe('subscriptionBody', () => {
  const subscription = (json: PushSubscriptionJSON) => ({ toJSON: () => json }) as unknown as PushSubscription;

  it('sends the endpoint and keys and nothing else', () => {
    const body = subscriptionBody(
      subscription({
        endpoint: 'https://fcm.googleapis.com/fcm/send/x',
        expirationTime: null,
        keys: { p256dh: 'P', auth: 'A' },
      }),
    );
    expect(body).toEqual({ endpoint: 'https://fcm.googleapis.com/fcm/send/x', keys: { p256dh: 'P', auth: 'A' } });
  });

  it('refuses a subscription without keys rather than sending half of one', () => {
    expect(() => subscriptionBody(subscription({ endpoint: 'https://x', keys: {} }))).toThrow(/incomplete/);
  });
});
