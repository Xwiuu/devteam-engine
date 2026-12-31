/** The mission, drawn as the reader scrolls. The same three developers and commits stay on stage from the first step to the last; the camera goes to whoever is at work.
    The commit in the middle, a41f09c, is the protagonist: it is refused here, and the reader holds it at the gate below. */
import { cells, clamp, ease, figure, gaze, noise, pointer, reduced, screen, trace, unlit, type Screen } from './display';
import { S, type Role, type State } from './sprites';

const bits = new Uint8Array(S * S);
/** A commit: a block of cells, solid once checked, hollow before. */
export function commit(s: Screen, x: number, y: number, k: number, kind: 'new' | 'ok' | 'bad', size = 7) {
  bits.fill(0); const v = kind === 'bad' ? 2 : 1, o = 16 - Math.floor(size / 2);
  for (let j = 0; j < size; j++) for (let i = 0; i < size; i++) { const edge = i === 0 || j === 0 || i === size - 1 || j === size - 1, cross = i === j || i === size - 1 - j; if (edge || kind === 'ok' || (kind === 'bad' && cross)) bits[(o + j) * S + o + i] = v; }
  s.ctx.fillStyle = s.bg; s.ctx.fillRect(Math.round(x - 16 * k) + o * k, Math.round(y - 16 * k) + o * k, size * k, size * k); cells(s, bits, Math.round(x - 16 * k), Math.round(y - 16 * k), k);
}
/** Where the camera looks in each step: the centre, as parts of the stage, and how close. */
const VIEWS = [[.32, .43, 1.18], [.4, .43, 1.25], [.36, .62, 1.35], [.42, .62, 1.35], [.52, .62, 1.35], [.6, .62, 1.3], [.56, .63, 1.5], [.5, .5, 1]];
export function story(root: HTMLElement) {
  const steps = [...root.querySelectorAll<HTMLElement>('[data-step]')], canvas = root.querySelector<HTMLCanvasElement>('[data-stage]')!; let p = 0;
  const where = () => { const mid = innerHeight * (innerWidth < 1024 ? .74 : .55); let v = 0; steps.forEach((e, i) => { const r = e.getBoundingClientRect(); if (r.top < mid) v = i + clamp((mid - r.top) / (i === steps.length - 1 ? r.height - innerHeight + mid : r.height)); }); return v; };
  const s = screen(canvas, 30, (s, t) => {
    const goal = where(); p = s.still ? Math.floor(goal) + .96 : p + (goal - p) * .22; const at = (i: number, a = 0, b = 1) => ease((p - i - a) / (b - a));
    const narrow = s.w < 700 * s.dpr, k = Math.max(1, Math.floor(Math.min(s.w / (narrow ? 172 : 166), s.h / 164))), X = (f: number) => Math.round(f * s.w), Y = (f: number) => Math.round(f * s.h), L = Math.max(2, k);
    unlit(s, Math.max(4, k), .05);
    // Between steps the camera glides; at rest its scale makes whole pixels of the cells.
    const n = Math.min(7, Math.floor(p)), near = (i: number) => Math.max(k, Math.round(k * VIEWS[i][2])) / k, go = n ? ease((p - n) / .3) : 1, from = Math.max(0, n - 1), z = near(from) + (near(n) - near(from)) * go;
    const look = (i: number, size: number) => { const h = size / z / 2, v = (VIEWS[from][i] + (VIEWS[n][i] - VIEWS[from][i]) * go) * size; return Math.round(size / 2 - clamp(v, h, size - h) * z); }, ox = look(0, s.w), oy = look(1, s.h);
    s.ctx.save(); s.ctx.setTransform(z, 0, 0, z, ox, oy);
    const mid = Y(.63), lanes = [Y(.41), mid, Y(.85)], x0 = X(.03), split = X(.13), gate = X(.7), out = X(.97), desk = X(.33), foot = 13 * k;
    const say = (r: Role, st: State, x: number, y: number, a = 1) => { if (a > .02) figure(s, r, st, x, y, k, t, r !== 'dev' && st === 'idle' ? [0, 0] : pointer.on && !s.still ? gaze(s, x * z + ox, (y - 16 * k) * z + oy) : [1, 0], a); };
    const text = (v: string, x: number, y: number, a = 1, bad = false, align: CanvasTextAlign = 'right', size = narrow ? 11 : 15) => { if (a <= .05) return; s.ctx.font = `${(size * s.dpr / z).toFixed(1)}px "DTE Terminal", monospace`; s.ctx.textAlign = align; s.ctx.fillStyle = bad ? s.bad : s.fg; s.ctx.globalAlpha = a; s.ctx.fillText(v, x, y); s.ctx.globalAlpha = 1; };

    // Worktrees: one line becomes three.
    trace(s, [[x0, mid], [split, mid]], L, at(1, .1, .7));
    lanes.forEach((y, i) => { const g = at(2, .05 + i * .08, .7 + i * .1); trace(s, [[split, mid], [split + Math.abs(y - mid) * .35, y], [desk - 19 * k, y]], L, g); trace(s, [[desk + 19 * k, y], [X(.53), y]], L, at(3, .05 + noise(i) * .3, .7)); trace(s, [[X(.53), y], [gate - 4 * k, y]], L, at(5, 0, .25));
      // and each developer gets a room of glass
      const room = at(2, .45 + i * .1, .9 + i * .03) * (1 - at(7, 0, .25)); if (room > 0) { const w = 19 * k, h = 35 * k, top = y - 20 * k; trace(s, [[desk - w, top + h], [desk - w, top], [desk + w, top], [desk + w, top + h], [desk - w, top + h]], Math.max(1, Math.round(k * .75)), room, s.fg, .55, 2); } });

    // The gate, with a lamp for each lane
    const g = at(5, 0, .22), open = at(7, .3, .6); if (g > 0) { const top = Y(.31), bot = Y(.97); const stops = [top, ...lanes.flatMap((y) => [y - 7 * k, y + 7 * k]), bot]; for (const x of [-1, 1]) for (let i = 0; i < stops.length; i += 2) trace(s, [[gate + x * 3 * k, stops[i]], [gate + x * 3 * k, stops[i + 1]]], 2 * k, g); lanes.forEach((y) => { const half = 7 * k * (1 - open); if (half > k) { s.ctx.fillStyle = s.fg; s.ctx.fillRect(gate - k, y - half, 2 * k, half * 2); } }); }

    // Commits travel along their lanes. The second is refused, falls back, and is replaced.
    lanes.forEach((y, i) => {
      const made = at(3, .25 + i * .15, .5 + i * .15); if (made <= 0) return; const start = X(.45), stop = gate - 11 * k, test = at(5, .25 + i * .14, .4 + i * .14), wait = X(.53), merge = at(7, .4 + i * .08, .75 + i * .05);
      let x = start + (wait - start) * made + (stop - wait) * at(5, 0, .25), yy = y, kind: 'new' | 'ok' | 'bad' = test > .9 ? 'ok' : 'new';
      if (i === 1) { if (test > .9) kind = 'bad'; const back = at(5, .62, .95); x -= (stop - wait) * back * (1 - at(6, .55, .9)); if (p > 6.3) { kind = p > 6.92 ? 'ok' : 'new'; x = start + (stop - start) * at(6, .4, .85); } if (back > 0 && back < 1 && p < 6) yy += Math.round(Math.abs(Math.sin(back * 9)) * -4) * k; }
      if (merge > 0) { x += (gate + 18 * k - x) * Math.min(1, merge * 2); if (merge > .5) { x = gate + 18 * k; yy = y + (mid - y) * (merge - .5) * 2; } }
      if (merge < .99) commit(s, x, yy, k, kind, i === 1 ? 11 : 7); text(i === 1 && p > 6.3 ? 'd07be52' : ['c17b3f0', 'a41f09c', '4be9d26'][i], x + 5 * k, yy - (i === 1 ? 9 : 7) * k, made * (1 - merge), kind === 'bad');
      if (test > .9 && p < 7) text(kind === 'bad' ? 'exit 1' : kind === 'ok' ? 'exit 0' : '', gate + 8 * k, y + 2 * k, 1, kind === 'bad', 'left');
    });
    lanes.forEach((y) => trace(s, [[gate + 6 * k, y], [gate + 18 * k, y], [gate + 18 * k, mid]], L, at(7, .35, .75)));
    const end = at(7, .7, .95); trace(s, [[gate + 18 * k, mid], [out, mid]], 2 * L, end); if (end > .9) commit(s, out - 5 * k, mid, k, 'ok', 11); text('mission/M1', out, mid + 15 * k, end, false, 'right', narrow ? 12 : 20); if (root.classList.contains('go') !== p > 7.72) { root.classList.toggle('go'); s.refresh(); document.dispatchEvent(new Event('verdict')); }

    // The people. They step in, in whole cells, and stay.
    const top = Y(.25), drop = (a: number) => Math.round((1 - a) * -Y(.3) / k) * k;
    say('cto', p < .55 ? 'planning' : p < 1.35 ? 'communicating' : p > 7.6 ? 'completed' : p > 7.05 ? 'reviewing' : 'idle', X(.1), top);
    say('pe', p < 1.1 ? 'idle' : p < 1.95 ? 'planning' : p < 2.4 ? 'communicating' : p < 7 ? 'idle' : 'idle', X(narrow ? .33 : .28), top + drop(at(0, .14, .42)));
    lanes.forEach((y, i) => { const into = at(2, .3 + i * .1, .7 + i * .1), qx = X(.36 + i * (narrow ? .22 : .17)), inn = at(0, .3 + i * .1, .62 + i * .1), x = Math.round((qx + (desk - qx) * into) / k) * k, yy = mid + foot + (y - mid) * into;
      const st: State = p < 2.7 ? 'idle' : p < 3.75 + i * .08 ? 'coding' : i === 1 && p > 5.6 && p < 6.12 ? 'blocked' : i === 1 && p > 6.1 && p < 6.6 ? 'coding' : p > 7.75 ? 'completed' : 'idle'; say('dev', st, x + Math.round((1 - inn) * (s.w * .8) / k) * k, yy); });
    // Your sentence, then the criteria taken from it. When the work starts they are locked away.
    const sheet = 1 - at(1, .75, 1); if (sheet > 0 && p >= 0) { const w = 34 * k, h = 40 * k, x = X(narrow ? .13 : .12) - w / 2, y = mid - h / 2 + Math.round((1 - sheet) * s.h / k) * k, ln = (n: number, j: number, len: number, q: number) => { s.ctx.fillStyle = s.fg; s.ctx.fillRect(x + n * k, y + j * k, Math.round(len * clamp(q)) * k, 2 * k); };
      trace(s, [[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]], L); const wr = p * 7 + .6; ln(4, 5, 26, wr); ln(4, 10, 17, wr - 1);
      for (let i = 0; i < 3; i++) { const q = at(0, .5 + i * .12, .6 + i * .12); if (q > 0) { const yy = y + (18 + i * 7) * k; s.ctx.fillStyle = s.fg; s.ctx.fillRect(x + 4 * k, yy, 5 * k, k); s.ctx.fillRect(x + 4 * k, yy + 4 * k, 5 * k, k); s.ctx.fillRect(x + 4 * k, yy, k, 5 * k); s.ctx.fillRect(x + 8 * k, yy, k, 5 * k); ln(12, 19 + i * 7, [16, 12, 18][i], q); } } }
    // Task cards, one for each developer
    for (let i = 0; i < 3; i++) { const c = at(1, .25 + i * .12, .6 + i * .12); if (c > 0 && p < 2.12) { const tx = X(.36 + i * (narrow ? .22 : .17)), sx = X(narrow ? .33 : .28); commit(s, sx + (tx - sx) * c, top - 10 * k + (mid - 27 * k - top + 10 * k) * c, k, 'new', 7); } }
    // The second reader walks from lane to lane
    const r = p > 4 && p < 5.05 ? 1 : 0; if (r) { const n = Math.min(2, Math.floor((p - 4) / .32)), q = ease(((p - 4) % .32) / .1), a = lanes[Math.max(0, n - 1)], y = Math.round((a + (lanes[n] - a) * q) / k) * k; say('pe', 'reviewing', X(.53) + 25 * k, y + foot); }
    // The three who judge the whole
    (['devops', 'qa', 'security'] as const).forEach((r, i) => { const a = at(7, .02 + i * .05, .2 + i * .05); if (a > 0) say(r, p > 7.45 + i * .06 ? 'completed' : 'testing', X((narrow ? .53 : .58) + i * (narrow ? .18 : .165)), top + drop(a)); });
    s.ctx.restore();
  });
  let was = -1; addEventListener('scroll', () => { if (!reduced()) return; const n = Math.floor(where()); if (n !== was) { was = n; s.poke(); } }, { passive: true });
  steps.forEach((e, i) => new IntersectionObserver(([x]) => { if (x.isIntersecting) steps.forEach((o, j) => o.classList.toggle('now', i === j)); }, { rootMargin: '-50% 0px -49% 0px' }).observe(e));
  return s;
}
