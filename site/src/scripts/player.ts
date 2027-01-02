import { frameRows, rowHtml, type Recording } from './terminal';

/** Phase limits of the engine's own demo, in seconds (rust/tui, 64 s loop). */
const PHASES = [6, 12, 43, 48, 56, 99], START = 28;

export function player(root: HTMLElement, reduced: () => boolean, w: { phases: string[]; first: string; lost: string; play: string; pause: string; seconds: string }) {
  const seek = root.querySelector<HTMLInputElement>('[data-seek]')!, play = root.querySelector<HTMLButtonElement>('[data-play]')!;
  const phase = root.querySelector<HTMLElement>('[data-phase]')!, tabs = [...root.querySelectorAll<HTMLButtonElement>('[data-screen]')];
  const wide = matchMedia('(width >= 48rem)'), cache = new Map<string, Promise<Recording>>();
  let screen = '1', frame = +seek.value, playing = false, visible = false, wanted = !reduced(), held = false, timer = 0, ticket = 0, total = +seek.max + 1, shown: number[] = [];

  const kind = () => (wide.matches ? 'wide' : 'narrow');
  const load = (k: string) => {
    if (!cache.has(k)) cache.set(k, fetch(`${import.meta.env.BASE_URL}data/tui-${k}.json`).then((r) => { if (!r.ok) throw new Error(String(r.status)); return r.json(); }).catch((e) => { cache.delete(k); throw e; }));
    return cache.get(k)!;
  };
  async function draw() {
    const mine = ++ticket, k = kind();
    let rec: Recording;
    try { rec = await load(k); } catch { set(false); phase.textContent = w.lost; return; }
    if (mine !== ticket) return;
    if (!rec.screens[screen]) { screen = '1'; mark(); }
    total = rec.screens[screen].frames.length; if (frame >= total) frame = 0; seek.max = String(total - 1);
    const lines = root.querySelector(`[data-term="${k}"] pre`)!.children, rows = frameRows(rec, screen, frame);
    rows.forEach((r, y) => { if (shown[y] !== r) lines[y].innerHTML = rowHtml(rec, r); });
    shown = rows;
    const s = frame / rec.fps; phase.textContent = screen === 's' ? w.first : w.phases[PHASES.findIndex((t) => s < t)];
    seek.value = String(frame); seek.setAttribute('aria-valuetext', w.seconds.replace('{n}', String(Math.round(s))).replace('{p}', phase.textContent!));
  }
  const mark = () => tabs.forEach((t) => t.setAttribute('aria-pressed', String(t.dataset.screen === screen)));
  const tick = () => { frame = (frame + 1) % total; void draw(); };
  function set(on: boolean) {
    playing = on; play.textContent = on ? w.pause : w.play;
    clearInterval(timer); if (on) timer = window.setInterval(tick, 500);
  }
  const settle = () => { const on = visible && wanted && !document.hidden; if (on !== playing) set(on); };
  const choose = (k: string) => { if (k !== screen && tabs.some((t) => t.dataset.screen === k && t.offsetParent)) { if (k === 's') frame = 0; else if (screen === 's') frame = START; screen = k; mark(); void draw(); } };

  tabs.forEach((t) => t.addEventListener('click', () => choose(t.dataset.screen!)));
  play.addEventListener('click', () => { held = playing; wanted = !playing; set(wanted); if (wanted) void draw(); });
  seek.addEventListener('input', () => { held = true; wanted = false; set(false); frame = +seek.value; void draw(); });
  wide.addEventListener('change', () => { shown = []; void draw(); });
  document.addEventListener('visibilitychange', settle);
  new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible) void load(kind()).catch(() => {}); settle(); }, { threshold: .25 }).observe(root);
  return { settle: () => { wanted = !reduced() && !held; settle(); } };
}
