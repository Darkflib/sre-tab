import { deletePushSubscription, savePushSubscription } from '../api/endpoints';
import type { PushSubscriptionIn } from '../api/types';
import { readStoredValue, removeStoredValue, writeStoredValue } from '../lib/storage';

/**
 * The browser half of Web Push. The server half is app/push/; what is sent
 * is a digest at most every few hours, never one notification per item.
 *
 * Three facts about browsers shape this module:
 *
 * - iOS exposes `PushManager` only to a page opened from the home screen.
 *   In Safari proper the API is simply absent, so "unsupported" there would
 *   be wrong: the honest answer is "install it first".
 * - A subscription is bound to the server's public key. If the operator
 *   rotates it, the browser's existing subscription cannot be reused, and
 *   subscribing again with the new key throws until the old one is dropped.
 * - The subscription belongs to the browser, not the session. Signing in as
 *   someone else on the same device moves it to them on the next sync, which
 *   the server handles by endpoint (app/services/push.py). If that sync
 *   fails, the server row is still the previous account's, so the browser
 *   lets go of it: see `syncPushSubscription`.
 */

/**
 * Which account this browser's subscription was last stored for, by user
 * id. A hint, not a record: storage can be blocked or cleared, and both
 * read as "unknown", which is handled as the cautious case.
 */
export const PUSH_OWNER_STORAGE_KEY = 'dnd.push-owner';

function rememberOwner(ownerId: number): void {
  writeStoredValue(PUSH_OWNER_STORAGE_KEY, String(ownerId));
}

function forgetOwner(): void {
  removeStoredValue(PUSH_OWNER_STORAGE_KEY);
}

export type PushSupport = 'supported' | 'install-first' | 'unsupported';

export interface PushEnvironment {
  hasServiceWorker: boolean;
  hasPushManager: boolean;
  hasNotification: boolean;
  isIos: boolean;
  isStandalone: boolean;
}

export function readEnvironment(): PushEnvironment {
  const ua = navigator.userAgent;
  // iPadOS reports itself as a Mac; touch points are what give it away.
  const isIos = /iPad|iPhone|iPod/.test(ua) || (ua.includes('Macintosh') && navigator.maxTouchPoints > 1);
  const legacyStandalone = (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return {
    hasServiceWorker: 'serviceWorker' in navigator,
    hasPushManager: 'PushManager' in window,
    hasNotification: 'Notification' in window,
    isIos,
    isStandalone: legacyStandalone || window.matchMedia('(display-mode: standalone)').matches,
  };
}

export function classifySupport(env: PushEnvironment): PushSupport {
  if (env.hasServiceWorker && env.hasPushManager && env.hasNotification) return 'supported';
  if (env.isIos && !env.isStandalone) return 'install-first';
  return 'unsupported';
}

/** The server's base64url key, as `PushManager.subscribe` wants it. */
export function applicationServerKey(publicKey: string): Uint8Array<ArrayBuffer> {
  const base64 = publicKey.replace(/-/g, '+').replace(/_/g, '/');
  const padded = base64 + '='.repeat((4 - (base64.length % 4)) % 4);
  const binary = atob(padded);
  const bytes = new Uint8Array(new ArrayBuffer(binary.length));
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

function sameKey(left: ArrayBuffer | null | undefined, right: Uint8Array): boolean {
  if (!left) return false;
  const bytes = new Uint8Array(left);
  return bytes.length === right.length && bytes.every((value, index) => value === right[index]);
}

/** What the server stores. `expirationTime` is dropped: no service sets it. */
export function subscriptionBody(subscription: PushSubscription): PushSubscriptionIn {
  const json = subscription.toJSON();
  const p256dh = json.keys?.p256dh;
  const auth = json.keys?.auth;
  if (!json.endpoint || !p256dh || !auth) throw new Error('The browser returned an incomplete subscription.');
  return { endpoint: json.endpoint, keys: { p256dh, auth } };
}

export class PushPermissionError extends Error {
  readonly permission: NotificationPermission;

  constructor(permission: NotificationPermission) {
    super(
      permission === 'denied'
        ? 'Notifications are blocked for this site. Allow them in the browser or system settings, then try again.'
        : 'Notifications were not allowed.',
    );
    this.permission = permission;
  }
}

/** The worker registered by register.ts, or null — always null under `vite dev`. */
async function registration(): Promise<ServiceWorkerRegistration | null> {
  if (!('serviceWorker' in navigator)) return null;
  return (await navigator.serviceWorker.getRegistration('/')) ?? null;
}

export async function currentSubscription(): Promise<PushSubscription | null> {
  const reg = await registration();
  return reg ? reg.pushManager.getSubscription() : null;
}

export async function enablePush(publicKey: string, ownerId: number): Promise<void> {
  const permission = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission();
  if (permission !== 'granted') throw new PushPermissionError(permission);
  const reg = await registration();
  if (!reg) throw new Error('The app is not running from its installed build, so it cannot receive notifications.');

  const key = applicationServerKey(publicKey);
  let subscription = await reg.pushManager.getSubscription();
  if (subscription && !sameKey(subscription.options.applicationServerKey, key)) {
    // Made for a key the server no longer has: useless, and in the way.
    await subscription.unsubscribe();
    subscription = null;
  }
  subscription ??= await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
  try {
    await savePushSubscription(subscriptionBody(subscription));
    rememberOwner(ownerId);
  } catch (error) {
    // The settings screen reads "on" from the browser's subscription, so one
    // the server never stored would show as on while nothing can arrive.
    // Let it go, so the screen says off and offers the button again.
    try {
      await subscription.unsubscribe();
    } catch {
      // The save's failure is the one worth reporting.
    }
    throw error;
  }
}

export async function disablePush(): Promise<void> {
  const subscription = await currentSubscription();
  forgetOwner();
  if (!subscription) return;
  const { endpoint } = subscription;
  // Browser first: once it has let go, nothing can arrive, whatever the
  // server call does. A server row left behind is deleted the first time
  // its push service answers 410.
  await subscription.unsubscribe();
  await deletePushSubscription(endpoint);
}

/**
 * Let this browser's subscription go as its person signs out. Without
 * this the device keeps receiving the previous person's digest — their
 * count and newest title — until someone else signs in and the sync moves
 * it. Never throws: signing out must not depend on a push service.
 */
export async function releasePushSubscription(): Promise<void> {
  forgetOwner();
  let subscription: PushSubscription | null;
  try {
    subscription = await currentSubscription();
  } catch {
    return;
  }
  if (!subscription) return;
  const { endpoint } = subscription;
  // Each half on its own, unlike disablePush: if the browser will not let
  // go, the server must still stop sending, and the other way round.
  try {
    await subscription.unsubscribe();
  } catch {
    // The server half below still stops the digest.
  }
  try {
    await deletePushSubscription(endpoint);
  } catch {
    // The browser half above already stopped delivery; the row goes at its first 410.
  }
}

/**
 * Re-send this browser's subscription, if it has one, so the server's copy
 * follows a browser-side refresh of it and follows the device to whoever
 * is signed in. Silent: it is upkeep, and the settings screen is where a
 * failure is worth showing.
 *
 * A failure means different things depending on whose subscription it is.
 * For the account it was stored for, the server row is still theirs and
 * still right, so a transient failure keeps it: letting go would silently
 * turn notifications off. For anyone else — a session expired without a
 * sign-out, and a different account signed in on this device — the row
 * still belongs to the previous account, whose digest would keep arriving
 * here. The new account cannot delete another's row, but this browser can
 * stop accepting it: the push service then answers 410 and the server
 * deletes the row at its next send. An unknown owner is treated as a
 * handover, because the cost of being wrong that way is a switch to turn
 * back on, and the cost the other way is someone else's feed.
 */
export async function syncPushSubscription(userId: number): Promise<void> {
  try {
    if (!('Notification' in window) || Notification.permission !== 'granted') return;
    const subscription = await currentSubscription();
    if (!subscription) return;
    try {
      await savePushSubscription(subscriptionBody(subscription));
      rememberOwner(userId);
    } catch {
      // Read after the failure, not before the save: another tab's sync of
      // the same subscription may have succeeded meanwhile, and a stale
      // failure must not undo a transfer that worked.
      if (readStoredValue(PUSH_OWNER_STORAGE_KEY) === String(userId)) return;
      forgetOwner();
      await subscription.unsubscribe();
    }
  } catch {
    // Upkeep only; see above.
  }
}
