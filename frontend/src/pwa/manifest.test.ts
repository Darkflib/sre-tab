import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { THEME_COLOR } from '../theme/theme';

/**
 * The installability metadata is hand-written JSON and HTML that no
 * compiler reads, so these hold it to the things a browser checks. They are
 * the cheap half; scripts/check-pwa.mjs asks Chromium itself.
 */

const read = (relative: string) => readFileSync(fileURLToPath(new URL(relative, import.meta.url)), 'utf8');
const PUBLIC = new URL('../../public/', import.meta.url);

interface ManifestIcon {
  src: string;
  sizes: string;
  type: string;
  purpose?: string;
}

const manifest = JSON.parse(read('../../public/manifest.json')) as Record<string, unknown> & {
  icons: ManifestIcon[];
};
const indexHtml = read('../../index.html');
const tokens = read('../styles/tokens.css');

/** Width and height from a PNG's IHDR chunk, which always comes first. */
function pngSize(path: URL): [number, number] {
  const bytes = readFileSync(path);
  const signature = bytes.subarray(0, 8).toString('hex');
  if (signature !== '89504e470d0a1a0a') throw new Error(`${path.pathname} is not a PNG`);
  return [bytes.readUInt32BE(16), bytes.readUInt32BE(20)];
}

function publicFile(src: string): URL {
  expect(src.startsWith('/'), `${src} must be root-relative`).toBe(true);
  return new URL(`.${src}`, PUBLIC);
}

function surface(block: string): string {
  const start = tokens.indexOf(block);
  if (start === -1) throw new Error(`no ${block} in tokens.css`);
  const match = /--surface:\s*(#[0-9a-f]{6})/i.exec(tokens.slice(start));
  if (!match) throw new Error(`no --surface after ${block}`);
  return match[1].toLowerCase();
}

describe('manifest.json', () => {
  it('has what Chromium requires to offer installation', () => {
    expect(manifest.name).toEqual(expect.any(String));
    expect(manifest.short_name).toEqual(expect.any(String));
    expect(manifest.start_url).toBe('/feed');
    expect(manifest.scope).toBe('/');
    expect(manifest.id).toBe('/');
    expect(['standalone', 'fullscreen', 'minimal-ui']).toContain(manifest.display);
  });

  it('keeps the home-screen label short enough not to be truncated', () => {
    expect((manifest.short_name as string).length).toBeLessThanOrEqual(12);
  });

  it.each([
    ['192x192', 'any'],
    ['512x512', 'any'],
    ['512x512', 'maskable'],
  ])('declares a %s %s PNG', (sizes, purpose) => {
    const icon = manifest.icons.find(
      (entry) => entry.sizes === sizes && entry.type === 'image/png' && (entry.purpose ?? 'any') === purpose,
    );
    expect(icon, `no ${sizes} ${purpose} icon`).toBeDefined();
  });

  it('names only icons that exist, at the size they claim', () => {
    expect(manifest.icons.length).toBeGreaterThan(0);
    for (const icon of manifest.icons) {
      const file = publicFile(icon.src);
      expect(existsSync(file), `${icon.src} is missing`).toBe(true);
      if (icon.type === 'image/png') {
        const [width, height] = pngSize(file);
        expect(`${String(width)}x${String(height)}`, icon.src).toBe(icon.sizes);
      }
    }
  });

  it('paints the installed title bar in the header colour', () => {
    expect(manifest.theme_color).toBe(surface('\n:root {'));
  });
});

describe('index.html', () => {
  it('links the manifest and the icons it relies on', () => {
    for (const href of ['/manifest.json', '/favicon.svg', '/icons/apple-touch-icon.png']) {
      expect(indexHtml).toContain(`href="${href}"`);
      expect(existsSync(publicFile(href)), `${href} is missing`).toBe(true);
    }
  });

  it('gives iOS a 180px opaque touch icon', () => {
    expect(pngSize(publicFile('/icons/apple-touch-icon.png'))).toEqual([180, 180]);
  });

  it('matches the status bar to the header in each colour scheme', () => {
    expect(indexHtml).toContain(
      `<meta name="theme-color" content="${surface('\n:root {')}" media="(prefers-color-scheme: light)" />`,
    );
    expect(indexHtml).toContain(
      `<meta name="theme-color" content="${surface(":root[data-theme='dark'] {")}" media="(prefers-color-scheme: dark)" />`,
    );
  });

  it('agrees with the colours applyTheme switches to', () => {
    expect(THEME_COLOR).toEqual({ light: surface('\n:root {'), dark: surface(":root[data-theme='dark'] {") });
  });

  it('lets the installed app reach the screen edges, which the safe-area insets rely on', () => {
    expect(indexHtml).toMatch(/<meta name="viewport" content="[^"]*viewport-fit=cover/);
  });
});
