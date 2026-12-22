/**
 * Source management, for administrators.
 *
 * The server decides who that is: every route behind this page answers 403
 * to anyone else, so hiding the page is courtesy and not the control.
 *
 * An import is always previewed. The preview is the server running the
 * import and not committing it, so what is listed is what will happen, and
 * the file sent the second time is the one held here from the first.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, Navigate } from 'react-router-dom';

import { ApiError } from '../api/client';
import {
  addAdminSource,
  fetchAdminSources,
  importOpml,
  OPML_EXPORT_PATH,
  removeAdminSource,
  updateAdminSource,
} from '../api/endpoints';
import type { AdminSource, OpmlImportReport, Topic } from '../api/types';
import { useCatalogue } from '../catalogue/useCatalogue';
import { ErrorState, LoadingState } from '../components/States';
import { toggle } from '../feed/filters';
import { formatAbsolute, formatRelative } from '../lib/format';
import { slugify } from '../lib/slug';
import { useAuthenticatedSession } from '../session/useSession';

type Status = 'loading' | 'ready' | 'error';

function asApiError(cause: unknown): ApiError {
  return cause instanceof ApiError ? cause : new ApiError(0, 'Unexpected error.');
}

function count(number: number, noun: string): string {
  return `${number} ${noun}${number === 1 ? '' : 's'}`;
}

export function AdminFeedsPage() {
  const { user } = useAuthenticatedSession();
  return user.is_admin ? <FeedManager /> : <Navigate to="/settings" replace />;
}

function FeedManager() {
  const { reload: reloadCatalogue } = useCatalogue();
  const [status, setStatus] = useState<Status>('loading');
  const [sources, setSources] = useState<AdminSource[]>([]);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [notice, setNotice] = useState('');
  const [adding, setAdding] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetchAdminSources(controller.signal)
      .then((response) => {
        if (controller.signal.aborted) return;
        setSources(response.sources);
        setTopics(response.topics);
        setLoadError(null);
        setStatus('ready');
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(asApiError(cause));
        setStatus('error');
      });
    return () => {
      controller.abort();
    };
  }, [reloadToken]);

  // The list stays on screen while it is re-read, so a save does not
  // collapse the page under the reader; the filter bar and Settings read
  // the public catalogue, which has just changed too.
  const changed = useCallback(
    (message: string) => {
      setNotice(message);
      setReloadToken((value) => value + 1);
      reloadCatalogue();
    },
    [reloadCatalogue],
  );

  return (
    <div className="settings">
      <p className="feeds__back">
        <Link to="/settings">← Settings</Link>
      </p>
      <div className="settings__head">
        <h1>Manage feeds</h1>
        <p className="settings__status" role="status">
          {notice}
        </p>
      </div>
      <p className="settings__lede">
        These are the feeds this server fetches, for everyone who uses it. A new feed appears in a
        reader’s own feed once they tick it in their settings.
      </p>

      {status === 'loading' ? <LoadingState label="Loading the feeds" /> : null}
      {status === 'error' && loadError ? (
        <ErrorState
          error={loadError}
          what="the feeds"
          onRetry={() => {
            setStatus('loading');
            setReloadToken((value) => value + 1);
          }}
        />
      ) : null}

      {status === 'ready' ? (
        <>
          <OpmlSection onImported={changed} />

          <section className="settings__section" aria-labelledby="feeds-list">
            <div className="feeds__title">
              <h2 id="feeds-list">Feeds ({sources.length})</h2>
              {adding ? null : (
                <button
                  type="button"
                  className="button button--primary"
                  onClick={() => {
                    setAdding(true);
                  }}
                >
                  Add a feed
                </button>
              )}
            </div>

            {adding ? (
              <SourceForm
                topics={topics}
                onCancel={() => {
                  setAdding(false);
                }}
                onSaved={(name) => {
                  setAdding(false);
                  changed(`Added ${name}`);
                }}
              />
            ) : null}

            {sources.length === 0 ? (
              <p className="settings__hint">No feeds yet. Add one, or import an OPML file.</p>
            ) : (
              <ul className="token-list">
                {sources.map((source) => (
                  <SourceRow key={source.slug} source={source} topics={topics} onChanged={changed} />
                ))}
              </ul>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}

// --- OPML ---------------------------------------------------------------

function OpmlSection({ onImported }: { onImported: (message: string) => void }) {
  const [chosen, setChosen] = useState<Blob | null>(null);
  const [preview, setPreview] = useState<OpmlImportReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const reset = () => {
    setChosen(null);
    setPreview(null);
    if (input.current) input.current.value = '';
  };

  const run = (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    work()
      .catch((cause: unknown) => {
        setError(asApiError(cause));
      })
      .finally(() => {
        setBusy(false);
      });
  };

  const choose = (file: File) => {
    setPreview(null);
    run(async () => {
      let copy: Blob;
      try {
        // Read once, so an edit to the file on disk cannot come between
        // the preview and the import.
        copy = new Blob([await file.arrayBuffer()]);
      } catch {
        throw new ApiError(0, 'Could not read that file.');
      }
      const report = await importOpml(copy, true);
      setChosen(copy);
      setPreview(report);
    });
  };

  const confirm = () => {
    if (!chosen) return;
    run(async () => {
      const report = await importOpml(chosen, false);
      reset();
      onImported(`Imported ${count(report.added.length, 'feed')}`);
    });
  };

  return (
    <section className="settings__section" aria-labelledby="feeds-opml">
      <h2 id="feeds-opml">Import and export</h2>
      <p className="settings__hint">
        OPML is the format feed readers use to exchange subscriptions. Importing only adds feeds;
        ones already here are left as they are.
      </p>

      {error ? (
        <p className="banner banner--error" role="alert">
          {error.message}
        </p>
      ) : null}

      <div className="settings__field">
        <label className="settings__label" htmlFor="opml-file">
          Import an OPML file
        </label>
        <input
          ref={input}
          id="opml-file"
          type="file"
          accept=".opml,.xml,application/xml,text/xml,text/x-opml"
          disabled={busy}
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) choose(file);
          }}
        />
        <p className="settings__hint">You see what it would add before anything changes.</p>
      </div>

      {preview ? (
        <div className="token-reveal" role="status">
          <h3>
            {preview.added.length > 0
              ? `This adds ${count(preview.added.length, 'feed')}`
              : 'This file adds nothing new'}
          </h3>
          <ReportList title="New" show={preview.added.length > 0} open>
            {preview.added.map((entry) => (
              <li key={entry.feed_url}>
                <strong>{entry.name}</strong> — {entry.feed_url}{' '}
                <span className="settings__hint">
                  {entry.topics.length > 0 ? entry.topics.join(', ') : 'no topics'}
                </span>
              </li>
            ))}
          </ReportList>
          <ReportList
            title={`Refused (${preview.refused.length})`}
            show={preview.refused.length > 0}
            open
          >
            {preview.refused.map((entry, index) => (
              // The file may refuse the same URL twice, so it is no key.
              <li key={index}>
                <strong>{entry.name || entry.feed_url}</strong> — {entry.reason}
              </li>
            ))}
          </ReportList>
          <ReportList
            title={`Already here (${preview.skipped.length})`}
            show={preview.skipped.length > 0}
          >
            {preview.skipped.map((entry, index) => (
              <li key={index}>{entry.name}</li>
            ))}
          </ReportList>
          {preview.unmatched_labels.length > 0 ? (
            <p className="settings__hint">
              Folders that match no topic here: {preview.unmatched_labels.join(', ')}
            </p>
          ) : null}
          <div className="settings__account-actions">
            {preview.added.length > 0 ? (
              <button
                type="button"
                className="button button--primary"
                disabled={busy}
                onClick={confirm}
              >
                {busy ? 'Importing…' : `Import ${count(preview.added.length, 'feed')}`}
              </button>
            ) : null}
            <button type="button" className="button button--quiet" disabled={busy} onClick={reset}>
              {preview.added.length > 0 ? 'Cancel' : 'Close'}
            </button>
          </div>
        </div>
      ) : null}

      <a className="button" href={OPML_EXPORT_PATH} download>
        Export as OPML
      </a>
    </section>
  );
}

function ReportList({
  title,
  show,
  open = false,
  children,
}: {
  title: string;
  show: boolean;
  open?: boolean;
  children: ReactNode;
}) {
  if (!show) return null;
  return (
    <details open={open}>
      <summary>{title}</summary>
      <ul className="feeds__report">{children}</ul>
    </details>
  );
}

// --- one source ---------------------------------------------------------

function SourceRow({
  source,
  topics,
  onChanged,
}: {
  source: AdminSource;
  topics: Topic[];
  onChanged: (message: string) => void;
}) {
  const [mode, setMode] = useState<'view' | 'edit' | 'remove'>('view');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const run = (work: () => Promise<unknown>, message: string) => {
    setBusy(true);
    setError(null);
    work()
      .then(() => {
        onChanged(message);
      })
      .catch((cause: unknown) => {
        setError(asApiError(cause));
      })
      .finally(() => {
        setBusy(false);
      });
  };

  if (mode === 'edit') {
    return (
      <li className="token-list__row">
        <SourceForm
          source={source}
          topics={topics}
          onCancel={() => {
            setMode('view');
          }}
          onSaved={(name) => {
            setMode('view');
            onChanged(`Saved ${name}`);
          }}
        />
      </li>
    );
  }

  return (
    <li className="token-list__row">
      <div className="feeds__detail">
        <p className="token-list__label">
          <strong>{source.name}</strong>
          {source.enabled ? null : <span className="tag">disabled</span>}
          {source.enabled && source.last_error ? <span className="tag">failing</span> : null}
        </p>
        <p className="settings__hint feeds__url">{source.feed_url}</p>
        <p className="settings__hint">
          every {source.refresh_minutes} min · {source.topics.join(', ') || 'no topics'} ·{' '}
          {count(source.item_count, 'item')} ·{' '}
          {source.last_success_at ? (
            <>
              last fetched{' '}
              <time dateTime={source.last_success_at} title={formatAbsolute(source.last_success_at)}>
                {formatRelative(source.last_success_at)}
              </time>
            </>
          ) : (
            'never fetched'
          )}
        </p>
        {source.enabled && source.last_error ? (
          <p className="settings__status-error feeds__url">{source.last_error}</p>
        ) : null}
        {error ? (
          <p className="banner banner--error" role="alert">
            {error.message}
          </p>
        ) : null}
        {mode === 'remove' ? (
          <div className="danger-zone">
            <p>
              Removing {source.name} deletes its {count(source.item_count, 'stored item')} and{' '}
              {count(source.bookmark_count, 'bookmark')} readers have made of them. It cannot be
              undone. Disabling it stops fetching and keeps everything.
            </p>
            <div className="settings__account-actions">
              <button
                type="button"
                className="button button--danger"
                disabled={busy}
                onClick={() => {
                  run(() => removeAdminSource(source.slug), `Removed ${source.name}`);
                }}
              >
                Remove permanently
              </button>
              <button
                type="button"
                className="button button--quiet"
                onClick={() => {
                  setMode('view');
                }}
              >
                Cancel
              </button>
            </div>
          </div>
        ) : null}
      </div>

      {mode === 'view' ? (
        <div className="feeds__actions">
          <button
            type="button"
            className="button button--quiet"
            aria-label={`Edit ${source.name}`}
            onClick={() => {
              setMode('edit');
            }}
          >
            Edit
          </button>
          <button
            type="button"
            className="button button--quiet"
            aria-label={`${source.enabled ? 'Disable' : 'Enable'} ${source.name}`}
            disabled={busy}
            onClick={() => {
              run(
                () => updateAdminSource(source.slug, { enabled: !source.enabled }),
                `${source.enabled ? 'Disabled' : 'Enabled'} ${source.name}`,
              );
            }}
          >
            {source.enabled ? 'Disable' : 'Enable'}
          </button>
          <button
            type="button"
            className="button button--quiet"
            aria-label={`Remove ${source.name}`}
            onClick={() => {
              setMode('remove');
            }}
          >
            Remove
          </button>
        </div>
      ) : null}
    </li>
  );
}

function SourceForm({
  source,
  topics,
  onCancel,
  onSaved,
}: {
  source?: AdminSource;
  topics: Topic[];
  onCancel: () => void;
  onSaved: (name: string) => void;
}) {
  const [name, setName] = useState(source?.name ?? '');
  // Follows the name until it is typed into; fixed once the source exists.
  const [typedSlug, setTypedSlug] = useState<string | null>(null);
  const [feedUrl, setFeedUrl] = useState(source?.feed_url ?? '');
  const [websiteUrl, setWebsiteUrl] = useState(source?.website_url ?? '');
  const [iconUrl, setIconUrl] = useState(source?.icon_url ?? '');
  const [minutes, setMinutes] = useState(String(source?.refresh_minutes ?? 30));
  const [chosen, setChosen] = useState<string[]>(source?.topics ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const id = source ? `feed-${source.slug}` : 'feed-new';
  const slug = typedSlug ?? slugify(name);

  const submit = () => {
    setBusy(true);
    setError(null);
    const fields = {
      name,
      feed_url: feedUrl,
      website_url: websiteUrl,
      icon_url: iconUrl,
      refresh_minutes: Number.parseInt(minutes, 10),
      topics: chosen,
    };
    const save = source
      ? updateAdminSource(source.slug, fields)
      : addAdminSource({ slug, ...fields });
    save
      .then((saved) => {
        onSaved(saved.name);
      })
      .catch((cause: unknown) => {
        setError(asApiError(cause));
        setBusy(false);
      });
  };

  return (
    <form
      className="feeds__form"
      aria-label={source ? `Edit ${source.name}` : 'Add a feed'}
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      {error ? (
        <p className="banner banner--error" role="alert">
          {error.message}
        </p>
      ) : null}
      <TextField id={`${id}-name`} label="Name" value={name} onChange={setName} maxLength={255} />
      {source ? null : (
        <TextField
          id={`${id}-slug`}
          label="Slug"
          value={slug}
          onChange={setTypedSlug}
          maxLength={64}
          hint="Lower-case letters, digits, and single hyphens. It cannot be changed later."
        />
      )}
      <TextField
        id={`${id}-feed`}
        label="Feed URL"
        type="url"
        value={feedUrl}
        onChange={setFeedUrl}
        hint="RSS or Atom, over https."
      />
      <TextField
        id={`${id}-site`}
        label="Website URL"
        type="url"
        value={websiteUrl}
        onChange={setWebsiteUrl}
      />
      <TextField
        id={`${id}-icon`}
        label="Icon URL (optional)"
        type="url"
        value={iconUrl}
        onChange={setIconUrl}
        required={false}
        hint="Left empty, the feed’s own artwork is used."
      />
      <div className="settings__field">
        <label className="settings__label" htmlFor={`${id}-minutes`}>
          Refresh every (minutes)
        </label>
        <input
          id={`${id}-minutes`}
          className="input input--number"
          type="number"
          min={1}
          max={43200}
          step={1}
          required
          value={minutes}
          onChange={(event) => {
            setMinutes(event.target.value);
          }}
        />
      </div>
      <fieldset className="settings__field">
        <legend>Topics</legend>
        <p className="settings__hint">
          Given to every new item. An item with none is hidden whenever a reader filters by topic.
        </p>
        <ul className="option-grid">
          {topics.map((topic) => (
            <li key={topic.slug}>
              <label className="option">
                <input
                  type="checkbox"
                  checked={chosen.includes(topic.slug)}
                  onChange={() => {
                    setChosen(toggle(chosen, topic.slug));
                  }}
                />
                <span className="option__label">{topic.name}</span>
              </label>
            </li>
          ))}
        </ul>
      </fieldset>
      <div className="settings__account-actions">
        <button type="submit" className="button button--primary" disabled={busy}>
          {busy ? 'Saving…' : source ? 'Save changes' : 'Add feed'}
        </button>
        <button type="button" className="button button--quiet" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function TextField({
  id,
  label,
  value,
  onChange,
  type = 'text',
  maxLength = 2048,
  required = true,
  hint,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: 'text' | 'url';
  maxLength?: number;
  required?: boolean;
  hint?: string;
}) {
  return (
    <div className="settings__field">
      <label className="settings__label" htmlFor={id}>
        {label}
      </label>
      <input
        id={id}
        className="input feeds__input"
        type={type}
        value={value}
        maxLength={maxLength}
        required={required}
        autoComplete="off"
        aria-describedby={hint ? `${id}-hint` : undefined}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      />
      {hint ? (
        <p id={`${id}-hint`} className="settings__hint">
          {hint}
        </p>
      ) : null}
    </div>
  );
}
