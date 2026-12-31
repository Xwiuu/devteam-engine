// Draws the page's still images from the page itself: the hero without motion, the two sharing images, the icon.
// usage: npm run build && npm run preview &   node tools/stills.mjs   (then build again)
import { chromium } from 'playwright'; import fs from 'node:fs'; import { execFileSync } from 'node:child_process';
import { sprite, svgPath } from '../src/scripts/sprites.ts';
const b = await chromium.launch({ channel: 'chrome', args: ['--use-angle=gl-egl', '--ignore-gpu-blocklist'] }), U = process.env.PREVIEW || 'http://localhost:4321/devteam-engine/', webp = (a, z, q) => { execFileSync('magick', [a, '-quality', q, '-define', 'webp:alpha-quality=60', z]); fs.rmSync(a); };
for (const [n, w, h, d] of [['wide', 1440, 900, 1.34], ['tall', 390, 844, 2]]) {
  const p = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: d }); await p.goto(U); await p.waitForTimeout(3500);
  await p.addStyleTag({ content: '*{background:transparent!important}.top,.top-row,.key,.hint,.status,.wipe{visibility:hidden!important}' }); await p.locator('.loom').screenshot({ path: `public/art/${n}.png`, omitBackground: true }); webp(`public/art/${n}.png`, `public/art/loom-${n}.webp`, '55'); await p.close();
}
for (const [n, path] of [['en', ''], ['pt', 'pt-br/']]) {
  const p = await b.newPage({ viewport: { width: 1200, height: 630 }, locale: 'en-US' }); await p.goto(U + path); await p.addStyleTag({ content: 'nav,.key,.hint,.status,.act{display:none!important}.loom{height:400px!important;margin-top:-70px!important}' }); await p.waitForTimeout(3500);
  await p.screenshot({ path: `public/art/social-${n}.png` }); execFileSync('magick', [`public/art/social-${n}.png`, '-colors', '64', `public/art/social-${n}.png`]); await p.close();
}
const f = sprite('dev', 'planning', 0); f.fill(0, 24 * 32); for (let y = 0; y < 32; y++) for (let x = 0; x < 32; x++) if (x < 7 || x > 24) f[y * 32 + x] = 0;
fs.writeFileSync('public/favicon.svg', `<svg xmlns="http://www.w3.org/2000/svg" viewBox="4 1 24 24"><path fill="#a9bfae" d="M4 1h24v24H4z"/><path fill="#0e1310" d="${svgPath(f, 1).replaceAll('.86', '1')}"/></svg>\n`);
await b.close();
