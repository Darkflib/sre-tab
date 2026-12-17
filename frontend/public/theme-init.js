/*
 * Runs before first paint, synchronously, from a same-origin file (the
 * production CSP forbids inline script). Server-side preferences are
 * authoritative but only arrive with GET /me, so the last known choice is
 * mirrored into localStorage purely as a paint hint. Keep the storage key
 * in step with THEME_STORAGE_KEY in src/theme/theme.ts, and COLOURS with
 * THEME_COLOR there (theme-init.test.ts checks both).
 */
(function () {
  var KEY = 'dnd.theme';
  // The installed app's status bar. The theme-color metas sit above this
  // script in <head>, so they exist by now.
  var COLOURS = { light: '#ffffff', dark: '#161a21' };
  var stored;
  try {
    stored = window.localStorage.getItem(KEY);
  } catch {
    stored = null;
  }
  var choice = stored === 'light' || stored === 'dark' || stored === 'system' ? stored : 'system';
  var resolved =
    choice === 'system'
      ? window.matchMedia('(prefers-color-scheme: dark)').matches
        ? 'dark'
        : 'light'
      : choice;
  var root = document.documentElement;
  root.setAttribute('data-theme', resolved);
  root.style.colorScheme = resolved;
  var metas = document.querySelectorAll('meta[name="theme-color"]');
  for (var i = 0; i < metas.length; i += 1) metas[i].setAttribute('content', COLOURS[resolved]);
})();
