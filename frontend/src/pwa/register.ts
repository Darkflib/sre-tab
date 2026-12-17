import { BUILD, type BuildInfo } from '../lib/build';

/**
 * The worker's URL carries the build, so every deployment is a new script
 * URL and therefore a new worker with its own cache (public/sw.js reads `v`
 * back to name it). The version alone would leave two deployments of one
 * release sharing a cache full of the first one's assets.
 */
export function serviceWorkerUrl(build: Pick<BuildInfo, 'version' | 'shortCommit'>): string {
  const id = build.shortCommit ? `${build.version}+${build.shortCommit}` : build.version;
  return `/sw.js?v=${encodeURIComponent(id)}`;
}

/**
 * Production only. Under `vite dev` there is no /assets/ to cache and a
 * worker would only get between the developer and their edits.
 *
 * A failed registration is logged and otherwise ignored: the app works
 * exactly as it did before there was a worker, which is the point.
 */
export function registerServiceWorker(): void {
  if (!import.meta.env.PROD || !('serviceWorker' in navigator)) return;
  // After `load`, so installing the worker never competes with the first
  // render for bandwidth.
  const register = () => {
    navigator.serviceWorker.register(serviceWorkerUrl(BUILD), { scope: '/' }).catch((error: unknown) => {
      console.warn('Service worker registration failed', error);
    });
  };
  if (document.readyState === 'complete') register();
  else window.addEventListener('load', register, { once: true });
}
