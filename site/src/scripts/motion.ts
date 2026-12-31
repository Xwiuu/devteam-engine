import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import { SplitText } from 'gsap/SplitText';
import Lenis from 'lenis';
import { loom } from './loom';

const $$ = <T extends Element>(q: string) => [...document.querySelectorAll<T>(q)];

/** All movement of the page. Returns the function that takes every bit of it away again. */
export function motion(poster: () => void): () => void {
  gsap.registerPlugin(ScrollTrigger, SplitText);
  const off = new AbortController(), { signal } = off, fine = matchMedia('(hover: hover) and (pointer: fine)').matches;
  const lenis = new Lenis({ autoRaf: false, lerp: .12, anchors: true, stopInertiaOnNavigate: true });
  lenis.on('scroll', ScrollTrigger.update);
  const raf = (t: number) => lenis.raf(t * 1000); gsap.ticker.add(raf); gsap.ticker.lagSmoothing(0);
  const hero = document.querySelector<HTMLElement>('[data-hero]')!, splits: SplitText[] = []; let view: ReturnType<typeof loom> = null;
  const near = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { near.unobserve(e.target); ctx.add(() => heading(e.target as HTMLElement)); } }), { rootMargin: '70% 0px' });

  // Headings rise out of their own line, once. Each is split only when the reader comes near it.
  const heading = (h: HTMLElement) => splits.push(SplitText.create(h, { type: 'lines', mask: 'lines', linesClass: 'line', autoSplit: true, aria: 'none',
    onSplit: (s) => gsap.from(s.lines, { yPercent: 105, duration: 1, ease: 'expo.out', stagger: .08, scrollTrigger: { trigger: h, start: 'top 88%', once: true } }) }));

  const stages = [() => {
    // Lead: the sentence. It is painted from the first frame and only settles into place.
    const word = hero.querySelector<HTMLElement>('.loose')!, first = scrollY < 40;
    if (first) gsap.from('.hero h1 .l > span', { yPercent: 38, duration: 1, ease: 'expo.out', stagger: { each: .07, ease: 'power2.in' } });
    // "done" is only a claim: it hangs from one nail, swings when touched or scrolled, and never quite holds.
    const hang = 3.2, swing = (v: number) => gsap.timeline({ overwrite: 'auto' }).to(word, { rotation: hang + v, duration: .12, ease: 'power2.out' }).to(word, { rotation: hang, duration: 1.6, ease: 'elastic.out(1.1, .28)' });
    gsap.to(word, { rotation: hang, duration: 1.8, delay: first ? 1 : 0, ease: 'elastic.out(1.1, .3)' });
    let lx = 0, busy = 0; word.addEventListener('pointerenter', (e) => { lx = e.clientX; }, { signal });
    word.addEventListener('pointermove', (e) => { const v = e.clientX - lx; lx = e.clientX; const now = performance.now(); if (Math.abs(v) > 1 && now - busy > 90) { busy = now; swing(gsap.utils.clamp(-9, 11, v * .9)); } }, { signal });
    lenis.on('scroll', ({ velocity }: { velocity: number }) => { const now = performance.now(); if (scrollY < innerHeight && Math.abs(velocity) > 14 && now - busy > 260) { busy = now; swing(gsap.utils.clamp(-6, 6, velocity * .12)); } });
  }, () => {
    const figure = hero.querySelector<HTMLElement>('[data-loom]')!; view = loom(figure, poster); if (!view) poster();
    if (view) {
      const { s } = view; if (scrollY < 200) gsap.fromTo(s, { born: 0 }, { born: 1, duration: 2.2, ease: 'power1.out' });
      // Leaving the hero, the cable lies down flat: it becomes the branch graph of the mission.
      gsap.to(s, { flat: 1, ease: 'none', scrollTrigger: { trigger: figure, start: 'top 22%', end: 'bottom 12%', scrub: .5 } });
    }
  }, () => {
    // Handles: the label leans towards the pointer, the plate stays where it is.
    if (fine) $$<HTMLElement>('[data-magnetic]').forEach((b) => {
      const l = b.firstElementChild!, x = gsap.quickTo(l, 'x', { duration: .35, ease: 'power3' }), y = gsap.quickTo(l, 'y', { duration: .35, ease: 'power3' });
      b.addEventListener('pointermove', (e) => { const r = b.getBoundingClientRect(); x(((e.clientX - r.left) / r.width - .5) * 12); y(((e.clientY - r.top) / r.height - .5) * 8); }, { signal });
      b.addEventListener('pointerleave', () => { x(0); y(0); }, { signal });
    });
    void document.fonts.ready.then(() => { if (!signal.aborted) $$('main h2').forEach((h) => near.observe(h)); });
  }];
  // One stage per task, so that a slow phone can answer a touch between them.
  const ctx = gsap.context(() => {});
  const next = () => { const stage = stages.shift(); if (!stage || signal.aborted) return; ctx.add(stage); setTimeout(next); };
  setTimeout(next);
  return () => {
    off.abort(); near.disconnect(); ctx.revert(); const word = hero.querySelector('.loose'); gsap.killTweensOf(word); gsap.set(word, { clearProps: 'transform' }); splits.forEach((s) => s.revert()); view?.stop(); gsap.ticker.remove(raf); lenis.destroy();
    ScrollTrigger.refresh();
  };
}
