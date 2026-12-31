/** Six rooms of glass. Loose characters outside look for a way in and bounce off; the only pipe leads to the broker. */
import { clamp, figure, gaze, noise, pointer, screen, trace, unlit } from './display';

type Bit = { x: number; y: number; vx: number; vy: number; c: string };
export function glass(canvas: HTMLCanvasElement) {
  let bits: Bit[] = [], was = 0, knocked = -1, when = -9, size = '';
  const rooms = (w: number, h: number, dpr: number) => { const small = w / dpr < 1000, cols = small ? 3 : 6, rows = 6 / cols, k = Math.max(2, Math.floor(Math.min(w / cols / 46, h / rows / 62))), rw = 38 * k, rh = 40 * k; return { k, list: Array.from({ length: 6 }, (_, i) => ({ x: Math.round((i % cols + .5) * w / cols - rw / 2), y: Math.round((Math.floor(i / cols) + .42) * h / rows - rh / 2), w: rw, h: rh })) }; };
  const s = screen(canvas, 40, (s, t) => {
    const { k, list } = rooms(s.w, s.h, s.dpr), dt = Math.min(.05, t - was || .02), small = s.w / s.dpr < 1000; was = t; unlit(s, k, .06);
    if (size !== `${s.w}x${s.h}`) { size = `${s.w}x${s.h}`; bits = Array.from({ length: small ? 70 : 170 }, (_, i) => ({ x: noise(i) * s.w, y: noise(i + 400) * s.h, vx: (noise(i + 90) - .5) * 60 * s.dpr, vy: (noise(i + 60) - .5) * 60 * s.dpr, c: '~/.ssh$HOME@:*#%{}=+?'[i % 21] })); for (const b of bits) for (const r of list) if (b.x > r.x - 9 && b.x < r.x + r.w + 9 && b.y > r.y - 9 && b.y < r.y + r.h + 9) b.y = r.y - 14 * s.dpr; }
    const o = canvas.getBoundingClientRect(), mx = (pointer.x - o.left) * s.dpr, my = (pointer.y - o.top) * s.dpr;
    s.ctx.font = `${Math.round(Math.max(12, 3.6 * k / s.dpr) * s.dpr)}px "DTE Terminal", monospace`; s.ctx.textAlign = 'center'; s.ctx.textBaseline = 'middle'; s.ctx.fillStyle = s.fg; const e = 6 * s.dpr;
    for (const b of bits) {
      if (!s.still) {
        // the pointer drives them on, but the glass holds whatever the speed
        if (pointer.on) { const dx = b.x - mx, dy = b.y - my, d = Math.hypot(dx, dy), R = 130 * s.dpr; if (d < R && d > 1) { b.vx += dx / d * (1 - d / R) * 1500 * s.dpr * dt; b.vy += dy / d * (1 - d / R) * 1500 * s.dpr * dt; } }
        const v = Math.hypot(b.vx, b.vy), top = 34 * s.dpr; if (v > top) { b.vx *= .97; b.vy *= .97; } const m = Math.min(1, 700 * s.dpr / Math.max(1, v)); b.vx *= m; b.vy *= m;
        const nx = b.x + b.vx * dt, ny = b.y + b.vy * dt; let hx = nx < e || nx > s.w - e, hy = ny < e || ny > s.h - e;
        for (const r of list) if (nx > r.x - e && nx < r.x + r.w + e && ny > r.y - e && ny < r.y + r.h + e) { if (b.x <= r.x - e || b.x >= r.x + r.w + e) hx = true; else hy = true; }
        if (hx) b.vx *= -1; else b.x = nx; if (hy) b.vy *= -1; else b.y = ny;
      }
      s.ctx.globalAlpha = .62; s.ctx.fillText(b.c, b.x, b.y);
    }
    s.ctx.globalAlpha = 1;
    list.forEach((r, i) => {
      const hit = i === knocked && t - when < 1.4 && !s.still, x = r.x + r.w / 2, m = Math.max(2, Math.round(k * .7)); s.ctx.clearRect(r.x, r.y, r.w, r.h);
      const box: [number, number][] = [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.h], [r.x, r.y + r.h], [r.x, r.y]]; trace(s, box, m);
      if (hit) { for (let n = 0; n < 3; n++) { const q = clamp((t - when - n * .13) / .7); if (q <= 0 || q >= 1) continue; const o = Math.round(q * 16) * k; s.ctx.strokeStyle = s.fg; s.ctx.globalAlpha = 1 - q; s.ctx.lineWidth = m * 1.5; s.ctx.strokeRect(r.x - o, r.y - o, r.w + 2 * o, r.h + 2 * o); } s.ctx.globalAlpha = 1; }
      trace(s, [[r.x + 5 * k, r.y + 9 * k], [r.x + 9 * k, r.y + 5 * k]], m, 1, s.fg, .5); trace(s, [[r.x + 5 * k, r.y + 14 * k], [r.x + 14 * k, r.y + 5 * k]], m, 1, s.fg, .5); // the reflection
      figure(s, 'dev', hit ? 'idle' : (['coding', 'coding', 'testing', 'coding', 'planning', 'coding'] as const)[i], x, r.y + r.h - 3 * k, k, t + i * 1.3, gaze(s, x, r.y + r.h / 2, hit ? 9999 : 260));
      // the pipe: a request leaves, an answer comes back
      const y = r.y + r.h, down = Math.round(8 * k); trace(s, [[x, y], [x, y + down]], m); if (!s.still) { const q = (t * .45 + noise(i) * 3) % 1, d = q < .5 ? q * 2 : 2 - q * 2; s.ctx.fillRect(Math.round(x - 1.5 * k), Math.round(y + d * down), 3 * k, 3 * k); }
      if (i === 5 || r.y !== list[i + 1].y) trace(s, [[list[i - (small ? 2 : 5)].x + r.w / 2, y + down], [s.w - 4 * k, y + down], [s.w - 4 * k, s.h - 10 * k]], m);
    });
    // the broker, where every pipe ends
    const bw = 30 * k, bh = 12 * k; s.ctx.fillRect(s.w - bw - 2 * k, s.h - bh - 2 * k, bw, bh); s.ctx.fillStyle = s.bg; s.ctx.font = `${7 * k}px "DTE Terminal", monospace`; s.ctx.fillText('broker', s.w - bw / 2 - 2 * k, s.h - bh / 2 - 2 * k); s.ctx.fillStyle = s.fg;
  });
  canvas.addEventListener('pointerdown', (e) => { const o = canvas.getBoundingClientRect(), x = (e.clientX - o.left) * s.dpr, y = (e.clientY - o.top) * s.dpr, i = rooms(s.w, s.h, s.dpr).list.findIndex((r) => x > r.x && x < r.x + r.w && y > r.y && y < r.y + r.h); if (i >= 0) { knocked = i; when = performance.now() / 1000; } });
  let turn = 0; return { knock() { knocked = turn++ % 6; when = performance.now() / 1000; } };
}
