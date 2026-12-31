/** The page's liquid-crystal display: canvases of square cells, with a faint grid of unlit cells and the shadow a real panel casts behind its ink. */
import { S, sprite, type Bits, type Role, type State } from './sprites';

export interface Screen { canvas: HTMLCanvasElement; ctx: CanvasRenderingContext2D; w: number; h: number; dpr: number; fg: string; bg: string; bad: string; still: boolean; poke(): void; refresh(): void; stop(): void }
export const reduced = () => document.documentElement.dataset.motion === 'reduce';
export const pointer = { x: -1, y: -1, on: false };
addEventListener('pointermove', (e) => { pointer.x = e.clientX; pointer.y = e.clientY; pointer.on = true; }, { passive: true });
document.documentElement.addEventListener('pointerleave', () => { pointer.on = false; });

type Job = { due: number; gap: number; run(t: number): void; live: boolean };
const jobs = new Set<Job>(); let ticking = 0;
const frame = (ms: number) => { ticking = 0; for (const j of jobs) if (j.live && ms >= j.due) { j.due = ms + j.gap - 4; j.run(ms / 1000); } wake(); };
const wake = () => { if (!ticking && !document.hidden && [...jobs].some((j) => j.live)) ticking = requestAnimationFrame(frame); };
document.addEventListener('visibilitychange', wake);
/** Runs `draw` while `el` is on screen and motion is allowed. Nothing runs otherwise; `poke` draws one frame. */
export function loop(el: Element, fps: number, draw: (t: number, still: boolean) => void) {
  let visible = false, asked = false; const job: Job = { due: 0, gap: 1000 / fps, live: false, run: (t) => draw(t, false) };
  const set = () => { job.live = visible && !reduced(); wake(); if (visible && reduced()) poke(); };
  const poke = () => { if (!visible || job.live || asked) return; asked = true; requestAnimationFrame(() => { asked = false; if (!job.live) draw(2.6, true); }); };
  jobs.add(job); const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; set(); }, { rootMargin: '10%' }); io.observe(el);
  document.addEventListener('motionchange', set);
  return { poke, stop() { jobs.delete(job); io.disconnect(); document.removeEventListener('motionchange', set); } };
}
export function screen(canvas: HTMLCanvasElement, fps: number, draw: (s: Screen, t: number) => void): Screen {
  const s = { canvas, ctx: canvas.getContext('2d')!, w: 0, h: 0, dpr: 1, fg: '#000', bg: '#fff', bad: '#f00', still: true } as Screen;
  const l = loop(canvas, fps, (t, still) => { if (!s.w || s.dpr !== Math.min(2, devicePixelRatio)) size(); s.still = still; s.ctx.clearRect(0, 0, s.w, s.h); draw(s, t); });
  const size = () => { s.dpr = Math.min(2, devicePixelRatio); s.w = canvas.width = Math.round(canvas.clientWidth * s.dpr); s.h = canvas.height = Math.round(canvas.clientHeight * s.dpr); };
  s.refresh = () => { const c = getComputedStyle(canvas); s.fg = c.getPropertyValue('--fg').trim(); s.bg = c.getPropertyValue('--ground').trim(); s.bad = c.getPropertyValue('--bad').trim(); l.poke(); };
  s.poke = l.poke; s.refresh(); const ro = new ResizeObserver(() => { size(); if (!reduced()) { s.still = false; draw(s, performance.now() / 1000); } else l.poke(); }); ro.observe(canvas);
  s.stop = () => { l.stop(); ro.disconnect(); };
  return s;
}

/** Cells of one colour as a single path: the shadow first, then the ink. */
export function cells(s: Screen, b: Bits, x: number, y: number, k: number, alpha = 1, shadow = true) {
  const { ctx } = s, g = k > 3 ? Math.max(1, Math.round(k * .12)) : 0;
  for (const v of [1, 2]) {
    const path = new Path2D(); let any = false;
    for (let j = 0; j < S; j++) for (let i = 0; i < S; i++) if (b[j * S + i] === v) { any = true; path.rect(x + i * k, y + j * k, k - g, k - g); }
    if (!any) continue;
    ctx.fillStyle = v === 1 ? s.fg : s.bad;
    if (shadow && k > 2) { const [dx, dy] = lean(s, x + 16 * k, y + 16 * k, k); ctx.save(); ctx.globalAlpha = .16 * alpha; ctx.translate(dx, dy); ctx.fill(path); ctx.restore(); }
    ctx.globalAlpha = alpha; ctx.fill(path); ctx.globalAlpha = 1;
  }
}
/** The ink sits above the back of the panel, so its shadow moves as the reader does. */
function lean(s: Screen, x: number, y: number, k: number): [number, number] {
  const d = Math.min(10 * s.dpr, k * 1.1); if (!pointer.on || s.still) return [d * .7, d];
  const r = s.canvas.getBoundingClientRect(), c = (v: number) => Math.max(-1, Math.min(1, v));
  return [c((r.left + x / s.dpr - pointer.x) / 500) * d * 1.3, d * .5 + c((r.top + y / s.dpr - pointer.y) / 500) * d];
}
/** Where a figure at x, y (device pixels) should look to see the pointer. */
export function gaze(s: Screen, x: number, y: number, reach = 9999): [number, number] {
  if (!pointer.on || s.still) return [0, 0];
  const r = s.canvas.getBoundingClientRect(), dx = pointer.x - r.left - x / s.dpr, dy = pointer.y - r.top - y / s.dpr;
  if (Math.hypot(dx, dy) > reach) return [0, 0];
  const c = (v: number, m: number) => Math.max(-m, Math.min(m, Math.round(v))); const o: [number, number] = [c(dx / 70, 2), c(dy / 70, 2)];
  return o[0] || o[1] ? o : [0, 1];
}
const buf = new Uint8Array(S * S);
/** A crew member standing on `y`, centred on `x`. Ten poses a second, held like the frames of the terminal. */
export function figure(s: Screen, role: Role, state: State, x: number, y: number, k: number, t: number, look: [number, number] = [0, 0], alpha = 1) {
  cells(s, sprite(role, state, Math.floor(t * 10), look, buf), Math.round(x - 16 * k), Math.round(y - 31 * k), k, alpha);
}
const tiles = new Map<string, CanvasPattern>();
/** The unlit cells. */
export function unlit(s: Screen, k: number, alpha = .055) {
  const id = `${k}${s.fg}`; let p = tiles.get(id);
  if (!p) { const c = document.createElement('canvas'); c.width = c.height = k; const g = c.getContext('2d')!; g.fillStyle = s.fg; g.fillRect(0, 0, k - Math.max(1, Math.round(k * .14)), k - Math.max(1, Math.round(k * .14))); p = s.ctx.createPattern(c, 'repeat')!; tiles.set(id, p); }
  s.ctx.globalAlpha = alpha; s.ctx.fillStyle = p; s.ctx.fillRect(0, 0, s.w, s.h); s.ctx.globalAlpha = 1;
}
/** A line drawn in cells along points, up to `part` of its length. */
export function trace(s: Screen, pts: [number, number][], k: number, part = 1, color = s.fg, alpha = 1, dash = 0) {
  if (part <= 0) return; const { ctx } = s; let total = 0; for (let i = 1; i < pts.length; i++) total += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  let left = total * Math.min(1, part), n = 0; ctx.fillStyle = color; ctx.globalAlpha = alpha; ctx.beginPath(); const g = k > 3 ? 1 : 0;
  for (let i = 1; i < pts.length && left > 0; i++) { const [ax, ay] = pts[i - 1], [bx, by] = pts[i], l = Math.hypot(bx - ax, by - ay); for (let d = 0; d < Math.min(l, left); d += k) if (!dash || (n++ % (dash * 2)) < dash) ctx.rect(Math.round((ax + (bx - ax) * d / l) / k) * k, Math.round((ay + (by - ay) * d / l) / k) * k, k - g, k - g); left -= l; }
  ctx.fill(); ctx.globalAlpha = 1;
}
export const clamp = (v: number, a = 0, b = 1) => Math.max(a, Math.min(b, v));
export const ease = (v: number) => { v = clamp(v); return v * v * (3 - 2 * v); };
export const noise = (n: number) => { const x = Math.sin(n * 127.1) * 43758.5453; return x - Math.floor(x); };
