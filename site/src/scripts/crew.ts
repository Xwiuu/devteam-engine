/** The crew's room: one large figure, and the eight of them on a line that carries their messages. */
import { figure, gaze, noise, screen, trace, unlit, clamp, type Screen } from './display';
import { ROLES, type Role, type State } from './sprites';

/** The order in which a mission passes from hand to hand: from, to, what the receiver then does. */
const ROUND: [Role, Role, State][] = [['cto', 'pe', 'planning'], ['pe', 'dev', 'coding'], ['dev', 'pe', 'reviewing'], ['pe', 'devops', 'testing'], ['devops', 'qa', 'testing'], ['qa', 'security', 'testing'], ['security', 'release', 'planning'], ['release', 'cto', 'completed']];
const BEAT = 2.6;

export function crew(root: HTMLElement, words: Record<string, [string, string]>, states: Record<string, [string, string]>) {
  const big = root.querySelector<HTMLCanvasElement>('[data-big]')!, line = root.querySelector<HTMLCanvasElement>('[data-line]')!;
  const picks = [...root.querySelectorAll<HTMLButtonElement>('[data-role]')], acts = [...root.querySelectorAll<HTMLButtonElement>('[data-state]')];
  const name = root.querySelector<HTMLElement>('[data-name]')!, job = root.querySelector<HTMLElement>('[data-job]')!, doing = root.querySelector<HTMLElement>('[data-doing]')!;
  let role: Role = 'dev', state: State = 'coding', since = 0, stamp = 0;

  const show = () => {
    picks.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.role === role))); acts.forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.state === state)));
    const put = (e: HTMLElement, v: string) => { if (e.textContent !== v) e.textContent = v; }; put(name, words[role][0]); put(job, words[role][1]); put(doing, states[state][1]); stamp = performance.now() / 1000; a.poke(); b.poke();
  };
  const a = screen(big, 20, (s, t) => {
    const k = Math.max(3, Math.floor(Math.min(s.w / 40, s.h / 37))), x = s.w / 2, y = Math.round(s.h / 2 + 16 * k); unlit(s, k);
    // Changing over, the old picture has not quite left the glass: cells switch in rows, from the top.
    const since_ = s.still ? 1 : clamp((t - stamp) / .32), cut = Math.ceil(since_ * 34) * k;
    s.ctx.save(); s.ctx.beginPath(); s.ctx.rect(0, y - 33 * k, s.w, cut); s.ctx.clip(); figure(s, role, state, x, y, k, t, gaze(s, x, y - 18 * k)); s.ctx.restore();
  });
  const seats = (s: Screen) => { const o = line.getBoundingClientRect(); return new Map(picks.map((b) => { const r = b.getBoundingClientRect(); return [b.dataset.role as Role, [(r.left + r.width / 2 - o.left) * s.dpr, (b.firstElementChild!.getBoundingClientRect().top - o.top) * s.dpr, r.width * s.dpr] as const]; })); };
  const b = screen(line, 20, (s, t) => {
    const at = seats(s), w = at.get('cto')![2], k = Math.max(2, Math.min(Math.floor(w / 36), Math.floor(5 * s.dpr))); since ||= t; for (const [r, v] of at) at.set(r, [v[0], v[1] - 10 * k, v[2]]);
    const gone = Math.max(0, t - since), n = Math.floor(gone / BEAT), q = (gone % BEAT) / BEAT, [from, to] = ROUND[n % ROUND.length];
    const [x0, y0] = at.get(from)!, [x1, y1] = at.get(to)!, rail = (y: number) => y + 5 * k, m = Math.max(2, Math.round(k * .6));
    for (const y of new Set([...at.values()].map((v) => Math.round(v[1])))) trace(s, [[0, rail(y)], [s.w, rail(y)]], m, 1, s.fg, .3, 2);
    if (!s.still) { // the message runs along the rail, and the line behind it is lit
      const path: [number, number][] = [[x0, rail(y0)], ...(Math.abs(y0 - y1) > 4 ? [[s.w / 2, rail(y0)], [s.w / 2, rail(y1)]] as [number, number][] : []), [x1, rail(y1)]], g = clamp(q * 1.7);
      trace(s, path, m, g); let len = 0; const ls = path.slice(1).map((p, i) => { const l = Math.hypot(p[0] - path[i][0], p[1] - path[i][1]); len += l; return l; }); let d = len * g, i = 0; while (i < ls.length - 1 && d > ls[i]) d -= ls[i++];
      const f = ls[i] ? Math.min(1, d / ls[i]) : 1, x = path[i][0] + (path[i + 1][0] - path[i][0]) * f, y = path[i][1] + (path[i + 1][1] - path[i][1]) * f, e = 2 * k;
      s.ctx.fillStyle = s.fg; s.ctx.fillRect(Math.round(x - 3 * e), Math.round(y - 2 * e), 6 * e, 4 * e);
      s.ctx.globalCompositeOperation = 'destination-out'; for (const [dx, dy] of [[-2, -1], [-1, 0], [0, 0], [1, -1]]) s.ctx.fillRect(Math.round(x + dx * e), Math.round(y + dy * e), e - 1, e - 1); s.ctx.globalCompositeOperation = 'source-over';
    }
    for (const r of ROLES) {
      const [x, y] = at.get(r)!; let st: State = 'idle';
      if (r === role) st = state; else if (!s.still) { if (r === from && q < .6) st = 'communicating'; else for (let i = 0; i < 3; i++) { const j = n - i; if (j < 0) break; const [, to2, then] = ROUND[j % ROUND.length]; if (to2 === r && (i > 0 || q > .6)) { st = then; break; } } }
      figure(s, r, st, x, y + 3 * k, k, t, st === 'idle' ? gaze(s, x, y - 16 * k, 150) : gaze(s, x, y - 16 * k));
    }
  });
  picks.forEach((e) => e.addEventListener('click', () => { role = e.dataset.role as Role; show(); }));
  acts.forEach((e) => e.addEventListener('click', () => { state = e.dataset.state as State; show(); }));
  return { refresh() { a.refresh(); b.refresh(); } };
}
/** The crew asleep in a row. Whoever is nearest to the pointer wakes up and looks. */
export function asleep(canvas: HTMLCanvasElement) {
  screen(canvas, 12, (s, t) => {
    const cols = s.w / s.dpr < 700 ? 4 : 8, rows = 8 / cols, w = s.w / cols, k = Math.max(2, Math.floor(Math.min(w / 34, s.h / rows / 36))); unlit(s, k, .05);
    ROLES.forEach((r, i) => { const x = Math.round((i % cols + .5) * w), y = Math.round(s.h / rows * (Math.floor(i / cols) + .5) + 17 * k); figure(s, r, 'idle', x, y, k, t + i * .7, gaze(s, x, y - 14 * k, 130)); });
  });
}
/** A chapter's edge: its first cells are already there, the rest follow with the scroll. */
export function wipe(canvas: HTMLCanvasElement) {
  return screen(canvas, 30, (s) => {
    const k = Math.round(Math.max(12, s.canvas.clientWidth / 72) * s.dpr), rows = Math.ceil(s.h / k), r = canvas.getBoundingClientRect(), go = s.still ? .5 : clamp(1.15 - r.bottom / innerHeight);
    s.ctx.fillStyle = s.bg; for (let y = 0; y < rows; y++) for (let x = 0; x * k < s.w; x++) if (noise(x * 3.7 + y * 91.3) < ((y + 1) / rows) ** 1.6 * .55 + go * 1.25 * ((y + 1.5) / rows)) s.ctx.fillRect(x * k, s.h - (rows - y) * k, k, k);
  });
}
