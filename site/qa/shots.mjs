// Section screenshots of the built site. usage: node qa/shots.mjs [width...]   LANG_PATH=pt-br/ for Portuguese   (needs `npm run preview`)
import { chromium } from 'playwright';
const sizes = { 1440: 900, 820: 1180, 390: 844, 1920: 1080, 320: 640 };
const want = process.argv.slice(2).length ? process.argv.slice(2) : ['1440', '820', '390'];
const b = await chromium.launch({ channel: 'chrome', args: ['--use-angle=gl-egl', '--ignore-gpu-blocklist'] /* the software renderer draws tall canvases incompletely in screenshots */ });
await Promise.all(want.map(async (w) => {
  const c = await b.newContext({ locale: 'en-US', viewport: { width: +w, height: sizes[w] }, hasTouch: +w < 900, isMobile: +w < 900 }); const p = await c.newPage();
  p.on('console', (m) => m.type() === 'error' && console.log(w, 'console', m.text())); p.on('pageerror', (e) => console.log(w, 'pageerror', e.message));
  await p.goto('http://localhost:4321/devteam-engine/' + (process.env.LANG_PATH ?? '')); await p.waitForTimeout(1800);
  const H = await p.evaluate(() => document.documentElement.scrollHeight), vh = sizes[w]; let i = 0;
  for (let y = 0; y < H; y += vh * .9) { await p.evaluate((y) => scrollTo({ top: y, behavior: 'instant' }), y); await p.waitForTimeout(1300); await p.screenshot({ path: `qa/out/${process.env.LANG_PATH ? 'pt-' : ''}${w}-${String(i++).padStart(2, '0')}.jpg`, quality: 70, type: 'jpeg' }); }
  console.log(w, 'height', H, 'frames', i);
})); await b.close();
