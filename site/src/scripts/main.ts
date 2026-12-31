import { gate } from './gate';
import { player } from './player';
import { crew, asleep, wipe } from './crew';
import { story } from './story';
import { doorway } from './doorway';
import { glass } from './glass';

const $ = <T extends Element = HTMLElement>(q: string) => document.querySelector<T>(q)!, html = document.documentElement;
const w = JSON.parse($('#words').textContent!);
const reduced = () => html.dataset.motion === 'reduce';
const replay = player($('[data-player]'), reduced, w);
gate($('[data-gate]'), reduced, w);

// The scenes. Each is set up shortly before it is needed, so that opening the page stays light.
const soon = (q: string, make: (e: HTMLElement) => void) => { const e = $(q), io = new IntersectionObserver(([x]) => { if (x.isIntersecting) { io.disconnect(); make(e); } }, { rootMargin: '90% 0px' }); io.observe(e); };
soon('[data-crew]', (e) => crew(e, w.roles, w.state));
soon('[data-story]', story);
soon('[data-gate]', (e) => { const d = doorway(e, $('[data-door]'), () => $('[data-do="claim"]').click()); e.addEventListener('verdict', () => { d.refresh(); setTimeout(d.refresh, 50); }); });
soon('[data-glass]', (e) => { const g = glass(e as HTMLCanvasElement); $('[data-knock]').addEventListener('click', () => g.knock()); });
soon('[data-asleep]', (e) => asleep(e as HTMLCanvasElement));

soon('#crew [data-wipe]', (e) => edge(e)); soon('#gate [data-wipe]', (e) => edge(e));
function edge(c: HTMLElement) { const w = wipe(c as HTMLCanvasElement); document.addEventListener('verdict', () => { w.refresh(); setTimeout(w.refresh, 650); }); }

/** The still of the hero, for a page without motion or without WebGL. */
const poster = () => { const i = $<HTMLImageElement>('.poster'); if (i.hidden) { i.src = (innerWidth < 768 ? i.dataset.tall : i.dataset.wide)!; i.hidden = false; } };
// Motion: the system setting, or the visitor's own choice. It can change at any time.
let stop: (() => void) | null = null, ticket = 0;
const toggles = document.querySelectorAll<HTMLButtonElement>('[data-motion-toggle]');
async function apply() {
  const mine = ++ticket; toggles.forEach((t) => { t.textContent = reduced() ? w.motionOn : w.motionOff; }); document.dispatchEvent(new Event('motionchange')); replay.settle();
  if (reduced()) { stop?.(); stop = null; poster(); return; }
  const { motion } = await import('./motion'); await new Promise((r) => setTimeout(r)); if (mine === ticket && !stop) stop = motion(poster);
}
toggles.forEach((t) => t.addEventListener('click', () => { html.dataset.motion = reduced() ? 'full' : 'reduce'; try { localStorage.setItem('motion', html.dataset.motion); } catch { /* private mode */ } void apply(); }));
matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change', (e) => { html.dataset.motion = e.matches ? 'reduce' : 'full'; try { localStorage.removeItem('motion'); } catch { /* private mode */ } void apply(); });
void apply();

// Language: remember the choice, and where the reader was.
document.querySelectorAll<HTMLAnchorElement>('[data-lang]').forEach((a) => a.addEventListener('click', () => {
  try {
    localStorage.setItem('lang', a.dataset.lang!); const all = [...document.querySelectorAll<HTMLElement>('main > section, footer')], s = all.findLast((e) => e.getBoundingClientRect().top <= 80) ?? all[0], r = s.getBoundingClientRect();
    const part = s.dataset.part, q = s.id ? `#${s.id}` : s.tagName === 'FOOTER' ? 'footer' : part ? `[data-part="${part}"]` : '[data-hero]'; sessionStorage.setItem('at', JSON.stringify({ q, f: -r.top / r.height }));
  } catch { /* private mode: the link still works */ }
}));
// The open menu covers the page, so nothing behind it may take the focus.
const behind = (on: boolean) => document.querySelectorAll('.skip, header, main, footer').forEach((e) => e.toggleAttribute('inert', on));
$('#menu').addEventListener('toggle', (e) => behind((e as ToggleEvent).newState === 'open')); $('#menu').addEventListener('beforetoggle', (e) => { if ((e as ToggleEvent).newState === 'closed') behind(false); });
$('#menu').addEventListener('click', (e) => { if ((e.target as Element).closest('a')) $('#menu').hidePopover(); });

// The bar takes the ground of the section under it, and marks where the reader is.
const bar = document.querySelector<HTMLElement>('[data-top]')!, links = [...bar.querySelectorAll<HTMLAnchorElement>('nav > a')];
let under: Element | null = null;
const paint = () => { if (under) { const c = getComputedStyle(under); bar.style.setProperty('--ground', c.getPropertyValue('--ground')); bar.style.setProperty('--fg', c.getPropertyValue('--fg')); } };
const mark = (es: IntersectionObserverEntry[]) => { for (const e of es) if (e.isIntersecting) {
  under = e.target; paint(); links.forEach((l) => (l.hash === `#${under!.id || (under as HTMLElement).dataset.part}` ? l.setAttribute('aria-current', 'true') : l.removeAttribute('aria-current')));
} };
// A line one pixel high, just under the bar. Its margins depend on the window's height; Firefox reports nothing for a line without height.
let line: IntersectionObserver | null = null;
const watch = () => { line?.disconnect(); line = new IntersectionObserver(mark, { rootMargin: `-68px 0px ${69 - document.documentElement.clientHeight}px 0px` }); document.querySelectorAll('[data-ground]:not([data-top])').forEach((s) => line!.observe(s)); };
addEventListener('resize', watch); watch();
document.addEventListener('verdict', paint);

const copied = document.querySelector<HTMLElement>('[data-copied]')!;
document.querySelectorAll<HTMLButtonElement>('[data-copy]').forEach((b) => b.addEventListener('click', async () => {
  const label = b.firstChild!, code = document.getElementById(b.dataset.copy!)!; let ok = true;
  try { await navigator.clipboard.writeText(code.textContent!); } catch { ok = false; getSelection()?.selectAllChildren(code); }
  label.textContent = ok ? w.copied : w.selected; copied.textContent = ok ? w.copiedLong : w.selectedLong;
  setTimeout(() => { label.textContent = w.copy; copied.textContent = ''; }, 2000);
}));
