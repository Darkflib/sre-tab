/**
 * Notifications, on the Settings page.
 *
 * Per device rather than per account, because that is what a push
 * subscription is: turning it on here says nothing about the laptop. The
 * count of subscribed devices is shown so the account-wide picture is not
 * a mystery, but each device turns itself on and off.
 *
 * What is sent is decided server-side (app/push/digest.py): a digest at
 * most every N minutes saying how many unread items in your feed are new.
 * The copy says exactly that, because "notifications" alone reads as one
 * per item, and that promise would make people leave it off.
 */
import { useCallback, useEffect, useState } from 'react';

import { ApiError } from '../api/client';
import { fetchPushStatus, sendTestPush } from '../api/endpoints';
import type { PushStatus, PushTestResult } from '../api/types';
import { ErrorState, LoadingState } from '../components/States';
import {
  classifySupport,
  currentSubscription,
  disablePush,
  enablePush,
  readEnvironment,
  type PushSupport,
} from '../pwa/push';

export interface NotificationsDeps {
  support: () => PushSupport;
  permission: () => NotificationPermission;
  isSubscribed: () => Promise<boolean>;
  enable: (publicKey: string, ownerId: number) => Promise<void>;
  disable: () => Promise<void>;
  fetchStatus: (signal?: AbortSignal) => Promise<PushStatus>;
  sendTest: () => Promise<PushTestResult>;
}

const browserDeps: NotificationsDeps = {
  support: () => classifySupport(readEnvironment()),
  permission: () => ('Notification' in window ? Notification.permission : 'default'),
  isSubscribed: async () => (await currentSubscription()) !== null,
  enable: enablePush,
  disable: disablePush,
  fetchStatus: fetchPushStatus,
  sendTest: sendTestPush,
};

function describeInterval(minutes: number): string {
  if (minutes % 60 === 0) {
    const hours = minutes / 60;
    return hours === 1 ? 'an hour' : `${String(hours)} hours`;
  }
  return `${String(minutes)} minutes`;
}

function messageOf(cause: unknown): string {
  if (cause instanceof ApiError || cause instanceof Error) return cause.message;
  return 'Something went wrong.';
}

function devices(count: number): string {
  return `${String(count)} device${count === 1 ? '' : 's'}`;
}

/**
 * The test goes to every device the person has subscribed, and the counts
 * come back for all of them together, so none of this can be said about
 * this device in particular.
 */
export function describeTest(result: PushTestResult): string {
  const parts: string[] = [];
  if (result.delivered > 0) parts.push(`Sent to ${devices(result.delivered)}. It should arrive in a few seconds.`);
  if (result.removed > 0) {
    parts.push(
      `${devices(result.removed)} had stopped accepting notifications and ${result.removed === 1 ? 'was' : 'were'} removed. Turn notifications on again there.`,
    );
  }
  if (result.failed > 0) {
    parts.push(`The push service did not accept it for ${devices(result.failed)}. Try again in a minute.`);
  }
  return parts.join(' ') || 'No device is subscribed.';
}

export function NotificationsSection({ ownerId, deps = browserDeps }: { ownerId: number; deps?: NotificationsDeps }) {
  const [status, setStatus] = useState<PushStatus | null>(null);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [subscribed, setSubscribed] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const support = deps.support();

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([deps.fetchStatus(controller.signal), support === 'supported' ? deps.isSubscribed() : false])
      .then(([next, here]) => {
        if (controller.signal.aborted) return;
        setStatus(next);
        setSubscribed(here);
        setLoadError(null);
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(cause instanceof ApiError ? cause : new ApiError(0, 'Unexpected error.'));
      });
    return () => {
      controller.abort();
    };
  }, [deps, support, reloadToken]);

  const act = useCallback(
    async (work: () => Promise<string | null>) => {
      setBusy(true);
      setNotice(null);
      setFailure(null);
      try {
        setNotice(await work());
      } catch (cause) {
        setFailure(messageOf(cause));
      } finally {
        setBusy(false);
        setReloadToken((value) => value + 1);
      }
    },
    [],
  );

  const turnOn = () => {
    if (!status?.public_key) return;
    const key = status.public_key;
    void act(async () => {
      await deps.enable(key, ownerId);
      return 'Notifications are on for this device.';
    });
  };
  const turnOff = () => {
    void act(async () => {
      await deps.disable();
      return 'Notifications are off for this device.';
    });
  };
  const test = () => {
    void act(async () => describeTest(await deps.sendTest()));
  };

  let body: React.ReactNode;
  if (loadError) {
    body = (
      <ErrorState
        error={loadError}
        onRetry={() => {
          setReloadToken((value) => value + 1);
        }}
        what="notification settings"
      />
    );
  } else if (!status || subscribed === null) {
    body = <LoadingState label="Loading notification settings" />;
  } else if (!status.available) {
    body = <p className="settings__hint">This server is not set up to send notifications.</p>;
  } else if (support === 'install-first') {
    body = (
      <p className="settings__hint">
        On iPhone and iPad, notifications work only in the installed app. In Safari, tap Share, then Add to Home
        Screen. Open Dev News from the Home Screen and turn notifications on here.
      </p>
    );
  } else if (support === 'unsupported') {
    body = <p className="settings__hint">This browser cannot receive notifications.</p>;
  } else {
    const blocked = !subscribed && deps.permission() === 'denied';
    body = (
      <>
        <p className="settings__hint">
          At most one every {describeInterval(status.digest_interval_minutes)}, saying how many unread items in your
          feed are new. Never one per item.
        </p>
        <p className="settings__hint" data-testid="push-state">
          {subscribed ? 'On for this device.' : 'Off for this device.'}{' '}
          {status.subscriptions === 1
            ? '1 device in total.'
            : `${String(status.subscriptions)} devices in total.`}
        </p>
        {blocked ? (
          <p className="banner banner--notice" role="status">
            Notifications are blocked for this site. Allow them in the browser or system settings first.
          </p>
        ) : null}
        <div className="settings__account-actions">
          {subscribed ? (
            <>
              <button type="button" className="button" onClick={test} disabled={busy}>
                Send a test
              </button>
              <button type="button" className="button button--quiet" onClick={turnOff} disabled={busy}>
                Turn off
              </button>
            </>
          ) : (
            <button type="button" className="button button--primary" onClick={turnOn} disabled={busy || blocked}>
              Turn on for this device
            </button>
          )}
        </div>
      </>
    );
  }

  return (
    <section className="settings__section" aria-labelledby="settings-notifications">
      <h2 id="settings-notifications">Notifications</h2>
      {body}
      {notice ? (
        <p className="banner banner--notice" role="status">
          {notice}
        </p>
      ) : null}
      {failure ? (
        <p className="banner banner--error" role="alert">
          {failure}
        </p>
      ) : null}
    </section>
  );
}
