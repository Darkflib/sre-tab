// @vitest-environment happy-dom
import { act, createElement } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { PushStatus } from '../api/types';
import { describeTest, NotificationsSection, type NotificationsDeps } from './NotificationsSection';

/**
 * Mounted for real with the browser half injected: happy-dom has no
 * PushManager, and what is under test is which state the screen lands in
 * and what it asks for, not the browser's own API.
 */

const KEY = 'BPublicKey';
const OWNER = 7;

function status(overrides: Partial<PushStatus> = {}): PushStatus {
  return { available: true, public_key: KEY, subscriptions: 0, digest_interval_minutes: 240, ...overrides };
}

function deps(overrides: Partial<NotificationsDeps> = {}): NotificationsDeps & {
  enable: ReturnType<typeof vi.fn>;
  disable: ReturnType<typeof vi.fn>;
  sendTest: ReturnType<typeof vi.fn>;
} {
  let subscribed = false;
  return {
    support: () => 'supported',
    permission: () => 'default',
    isSubscribed: () => Promise.resolve(subscribed),
    fetchStatus: () => Promise.resolve(status({ subscriptions: subscribed ? 1 : 0 })),
    enable: vi.fn(() => {
      subscribed = true;
      return Promise.resolve();
    }),
    disable: vi.fn(() => {
      subscribed = false;
      return Promise.resolve();
    }),
    sendTest: vi.fn(() => Promise.resolve({ delivered: 1, removed: 0, failed: 0 })),
    ...overrides,
  } as never;
}

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => {
    root.unmount();
  });
  host.remove();
  vi.unstubAllGlobals();
});

async function settle(): Promise<void> {
  for (let turn = 0; turn < 5; turn += 1) {
    await act(async () => {
      await Promise.resolve();
    });
  }
}

async function render(injected: NotificationsDeps): Promise<void> {
  act(() => {
    root.render(createElement(NotificationsSection, { ownerId: OWNER, deps: injected }));
  });
  await settle();
}

function button(label: string): HTMLButtonElement {
  const found = [...host.querySelectorAll('button')].find((node) => node.textContent === label);
  if (!found) throw new Error(`no "${label}" button in: ${host.textContent}`);
  return found;
}

async function press(label: string): Promise<void> {
  act(() => {
    button(label).click();
  });
  await settle();
}

describe('NotificationsSection', () => {
  it('says what will be sent, in terms of the configured interval', async () => {
    await render(deps());
    expect(host.textContent).toContain('At most one every 4 hours');
    expect(host.textContent).toContain('Never one per item.');
  });

  it('turns on with the key the server offered, then shows it on', async () => {
    const injected = deps();
    await render(injected);

    await press('Turn on for this device');

    expect(injected.enable).toHaveBeenCalledWith(KEY, OWNER);
    expect(host.querySelector('[data-testid="push-state"]')?.textContent).toContain('On for this device.');
    expect(host.textContent).toContain('1 device in total.');
    expect(button('Send a test')).toBeTruthy();
  });

  it('turns off again', async () => {
    const injected = deps();
    await render(injected);
    await press('Turn on for this device');

    await press('Turn off');

    expect(injected.disable).toHaveBeenCalledOnce();
    expect(button('Turn on for this device')).toBeTruthy();
  });

  it('reports a test that arrived', async () => {
    const injected = deps();
    await render(injected);
    await press('Turn on for this device');

    await press('Send a test');

    expect(injected.sendTest).toHaveBeenCalledOnce();
    expect(host.textContent).toContain('It should arrive in a few seconds.');
  });

  it('shows why turning on failed', async () => {
    await render(deps({ enable: () => Promise.reject(new Error('Notifications were not allowed.')) }));

    await press('Turn on for this device');

    expect(host.querySelector('[role="alert"]')?.textContent).toBe('Notifications were not allowed.');
  });

  it('explains a block in the browser instead of offering a button that cannot work', async () => {
    await render(deps({ permission: () => 'denied' }));
    expect(button('Turn on for this device').disabled).toBe(true);
    expect(host.textContent).toContain('blocked for this site');
  });

  it('says so when the server cannot send, and offers nothing', async () => {
    await render(deps({ fetchStatus: () => Promise.resolve(status({ available: false, public_key: null })) }));
    expect(host.textContent).toContain('not set up to send notifications');
    expect(host.querySelectorAll('button')).toHaveLength(0);
  });

  it('tells an iPhone in Safari to install first', async () => {
    await render(deps({ support: () => 'install-first' }));
    expect(host.textContent).toContain('Add to Home Screen');
    expect(host.querySelectorAll('button')).toHaveLength(0);
  });

  it('says plainly when the browser cannot do it', async () => {
    await render(deps({ support: () => 'unsupported' }));
    expect(host.textContent).toContain('This browser cannot receive notifications.');
    expect(host.querySelectorAll('button')).toHaveLength(0);
  });
});

describe('describeTest', () => {
  it('reports the whole account, since the counts cannot single out this device', () => {
    expect(describeTest({ delivered: 0, removed: 1, failed: 1 })).toBe(
      '1 device had stopped accepting notifications and was removed. Turn notifications on again there. ' +
        'The push service did not accept it for 1 device. Try again in a minute.',
    );
  });

  it('does not hide a failure behind another device’s success', () => {
    const text = describeTest({ delivered: 2, removed: 0, failed: 1 });
    expect(text).toContain('Sent to 2 devices.');
    expect(text).toContain('did not accept it for 1 device');
  });

  it('says so when nothing was subscribed', () => {
    expect(describeTest({ delivered: 0, removed: 0, failed: 0 })).toBe('No device is subscribed.');
  });
});
