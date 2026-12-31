/** The gate as an object: a barrier, three lamps, and your commit, which can be picked up and pushed. */
import { figure, gaze, pointer, reduced, screen, trace, unlit } from './display';
import { commit } from './story';

export function doorway(root: HTMLElement, canvas: HTMLCanvasElement, claim: () => void) {
  let y = 1, vy = 0, open = 0, hold = false, grip = 0, state = '', shake = -9; const items = [...root.querySelectorAll<HTMLElement>('[data-criterion]')];
  const geo = (w: number, h: number) => { const k = Math.max(2, Math.floor(Math.min(w / 70, h / 112))); return { k, bar: Math.round(h * .4), rest: h - 44 * k, top: Math.round(h * .12) }; };
  const s = screen(canvas, 60, (s, t) => {
    const { k, bar, rest, top } = geo(s.w, s.h), x = Math.round(s.w / 2), now = root.dataset.state!; unlit(s, k);
    if (now !== state) { if (now === 'no') shake = t; state = now; }
    const go = now === 'go'; open = s.still ? +go : open + (+go - open) * .12;
    // where the commit wants to be: in your hands, at the lamps while they run, or through
    const running = items.some((i) => i.dataset.result === 'run'), goal = go ? 0 : running ? (bar + 12 * k - top) / (rest - top) : 1;
    if (s.still) y = goal; else if (!hold) { vy += (goal - y) * .035; vy *= .8; y += vy; }
    const cy = top + (rest - top) * y, m = Math.max(2, k);
    trace(s, [[x, 0], [x, top]], m, 1, s.fg, 1); trace(s, [[x, top], [x, bar - 9 * k]], m, 1, s.fg, go ? 1 : .35, go ? 0 : 2);
    // the barrier: two leaves that part
    const off = (t - shake < .35 && !s.still ? Math.round(Math.sin(t * 60) * 1.5) : 0) * k, leaf = Math.round((s.w / 2 - 2 * k) * (1 - open * .62)); s.ctx.fillStyle = s.fg;
    s.ctx.fillRect(off, bar - 4 * k, leaf, 8 * k); s.ctx.fillRect(s.w - leaf + off, bar - 4 * k, leaf, 8 * k); s.ctx.clearRect(off, bar - 2 * k, Math.max(0, leaf - 2 * k), k); s.ctx.clearRect(s.w - leaf + 2 * k + off, bar - 2 * k, leaf, k);
    items.forEach((li, i) => { const lx = x - (27 - i * 10) * k, ly = bar - 17 * k, r = li.dataset.result; s.ctx.fillStyle = r === 'fail' ? s.bad : s.fg; const a = 9 * k, l = lx - a / 2; s.ctx.fillRect(l, ly, a, k); s.ctx.fillRect(l, ly + a - k, a, k); s.ctx.fillRect(l, ly, k, a); s.ctx.fillRect(l + a - k, ly, k, a); if (r === 'pass' || (r === 'run' && (s.still || t % .3 < .15))) s.ctx.fillRect(l + 2 * k, ly + 2 * k, 5 * k, 5 * k); if (r === 'fail') for (let j = 0; j < 5; j++) { s.ctx.fillRect(l + (2 + j) * k, ly + (2 + j) * k, k, k); s.ctx.fillRect(l + (6 - j) * k, ly + (2 + j) * k, k, k); } });
    commit(s, x, cy, k, go ? 'ok' : items.some((i) => i.dataset.result === 'fail') ? 'bad' : 'new', 13);
    figure(s, 'dev', go ? 'completed' : state === 'no' && t - shake < 2.2 ? 'blocked' : running ? 'testing' : 'idle', x, s.h - 2 * k, k, running || go || state === 'no' ? t : 0, pointer.on && !running ? gaze(s, x, s.h - 18 * k) : [0, -1]);
  });
  const at = (e: { clientX: number; clientY: number }) => { const o = canvas.getBoundingClientRect(), { rest, top, k } = geo(s.w, s.h); return { v: ((e.clientY - o.top) * s.dpr - top) / (rest - top), near: Math.abs((e.clientX - o.left) * s.dpr - s.w / 2) < 14 * k, k: k / (rest - top) }; };
  canvas.addEventListener('pointerdown', (e) => { const a = at(e); if (root.dataset.state === 'go' || reduced() || !a.near || Math.abs(a.v - y) > a.k * 12) return; hold = true; grip = a.v - y; vy = 0; canvas.setPointerCapture(e.pointerId); canvas.classList.add('held'); e.preventDefault(); });
  canvas.addEventListener('pointermove', (e) => { const a = at(e); canvas.classList.toggle('near', a.near && Math.abs(a.v - y) < a.k * 12); if (!hold) return; const { bar, top, rest, k } = geo(s.w, s.h), stop = (bar + 12 * k - top) / (rest - top), v = a.v - grip; y = v < stop ? stop - (stop - v) * .12 : Math.min(1.04, v); if (v < stop - .06) { hold = false; vy = .05; canvas.classList.remove('held'); claim(); } });
  for (const n of ['pointerup', 'pointercancel'] as const) canvas.addEventListener(n, () => { hold = false; canvas.classList.remove('held'); });
  // A finger on the commit moves it; anywhere else it scrolls the page.
  canvas.addEventListener('touchstart', (e) => { const f = e.touches[0], a = at(f); if (!reduced() && root.dataset.state !== 'go' && a.near && Math.abs(a.v - y) < a.k * 12) e.preventDefault(); }, { passive: false });
  return s;
}
