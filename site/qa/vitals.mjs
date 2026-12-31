// Web vitals over a whole visit (wheel scrolling, clicks, keys), with the CPU slowed 4 times on the phone profile. usage: node qa/vitals.mjs
import { chromium } from 'playwright';
const b = await chromium.launch({ channel: 'chrome', args: ['--use-angle=gl-egl', '--ignore-gpu-blocklist'] });
for (const [n, o, slow] of [['desktop', { locale: 'en-US', viewport: { width: 1440, height: 900 } }, 1], ['phone, CPU 4x slower', { locale: 'en-US', viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }, 4]]) {
  const c = await b.newContext(o), p = await c.newPage(); const s = await c.newCDPSession(p); await s.send('Emulation.setCPUThrottlingRate', { rate: slow });
  await p.addInitScript(() => { window.v = { cls: 0, lcp: 0, inp: 0, frames: [] }; new PerformanceObserver((l) => l.getEntries().forEach((e) => { if (!e.hadRecentInput) v.cls += e.value; })).observe({ type: 'layout-shift', buffered: true }); new PerformanceObserver((l) => l.getEntries().forEach((e) => { v.lcp = e.startTime; })).observe({ type: 'largest-contentful-paint', buffered: true }); new PerformanceObserver((l) => l.getEntries().forEach((e) => { if (e.interactionId) v.inp = Math.max(v.inp, e.duration); })).observe({ type: 'event', durationThreshold: 16, buffered: true }); let t; const f = (n) => { if (t) v.frames.push(n - t); t = n; requestAnimationFrame(f); }; requestAnimationFrame(f); });
  await p.goto('http://localhost:4321/devteam-engine/'); await p.waitForTimeout(1200); await p.evaluate(() => { v.frames = []; }); await p.mouse.move(300, 500);
  for (let i = 0; i < 130; i++) { await p.mouse.wheel(0, 200); await p.waitForTimeout(60); }
  await p.evaluate(() => { v.scroll = v.frames; });
  for (const d of ['claim', 'run']) { await p.click(`[data-do="${d}"]`); await p.waitForTimeout(400); } await p.waitForTimeout(1500); await p.click('[data-do="fix"]'); await p.click('[data-screen="3"]'); await p.waitForTimeout(300); await p.keyboard.press('Tab'); await p.click('[data-play]'); await p.waitForTimeout(500);
  const r = await p.evaluate(() => { const f = [...v.scroll].sort((a, b) => a - b); return { LCP: Math.round(v.lcp), CLS: +v.cls.toFixed(4), 'worst interaction ms': v.inp, 'frame p50': +f[f.length >> 1].toFixed(1), 'frame p95': +f[Math.floor(f.length * .95)].toFixed(1), 'frames over 50 ms': f.filter((x) => x > 50).length, frames: f.length }; });
  console.log(n, JSON.stringify(r)); await c.close();
} await b.close();
