import { describe, expect, it } from 'vitest';

import { serviceWorkerUrl } from './register';

describe('serviceWorkerUrl', () => {
  it('names the version and commit, so each deployment is a new worker', () => {
    expect(serviceWorkerUrl({ version: '1.1.0', shortCommit: 'b734388' })).toBe('/sw.js?v=1.1.0%2Bb734388');
  });

  it('falls back to the version alone when the build was given no commit', () => {
    expect(serviceWorkerUrl({ version: '1.1.0', shortCommit: null })).toBe('/sw.js?v=1.1.0');
  });

  it('is served from the root, so its default scope is the whole app', () => {
    expect(serviceWorkerUrl({ version: '1.1.0', shortCommit: null }).startsWith('/sw.js?')).toBe(true);
  });
});
