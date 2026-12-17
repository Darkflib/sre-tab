// Renders the committed PWA icon PNGs from the two SVG sources in
// public/icons/. Run by hand after changing either SVG:
//
//   node scripts/render-icons.mjs
//
// It needs Playwright's Chromium, which this script does not install. The
// PNGs are committed rather than generated at build time so that `vite
// build` (and the container build) gains no rasteriser dependency.
import { readFileSync, writeFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const here = new URL('../public/icons/', import.meta.url);

// [source svg, output png, edge in px]. `any` icons keep their rounded
// corners; maskable and Apple icons are full-bleed because the platform
// applies its own mask, and iOS fills transparency with black.
const TARGETS = [
  ['icon.svg', 'icon-192.png', 192],
  ['icon.svg', 'icon-512.png', 512],
  ['icon-maskable.svg', 'icon-maskable-512.png', 512],
  ['icon-maskable.svg', 'apple-touch-icon.png', 180],
];

const browser = await chromium.launch();
try {
  for (const [source, output, edge] of TARGETS) {
    const svg = readFileSync(new URL(source, here), 'utf8');
    const page = await browser.newPage({ viewport: { width: edge, height: edge }, deviceScaleFactor: 1 });
    await page.setContent(
      `<!doctype html><html><body style="margin:0;background:transparent">` +
        svg.replace('<svg ', `<svg width="${edge}" height="${edge}" style="display:block" `) +
        `</body></html>`,
    );
    const png = await page.screenshot({ omitBackground: true, clip: { x: 0, y: 0, width: edge, height: edge } });
    writeFileSync(new URL(output, here), png);
    await page.close();
    console.log(`${output} ${edge}x${edge}`);
  }
} finally {
  await browser.close();
}
