/** The playable gate. A small state machine: a verdict belongs to one commit, and a new commit has no verdict. */
const COMMITS = ['a41f09c', 'd07be52', '5c93e1a', 'e8812f4', '90ab6d7'];

type Lines = { result: Record<string, string> } & Record<'already' | 'refused' | 'again' | 'running' | 'accepted' | 'failed' | 'fixed' | 'edited', string>;
export function gate(root: HTMLElement, reduced: () => boolean, w: Lines) {
  const say = root.querySelector<HTMLElement>('[data-say]')!, commit = root.querySelector<HTMLElement>('[data-commit]')!;
  const items = [...root.querySelectorAll<HTMLElement>('[data-criterion]')];
  const button = (n: string) => root.querySelector<HTMLButtonElement>(`[data-do="${n}"]`)!;
  const claim = button('claim'), run = button('run'), fix = button('fix'), edit = button('edit');
  let n = 0, fixed = false, claims = 0, ticket = 0;

  const on = (s: string) => s.replace('{c}', COMMITS[n]);
  const result = (li: HTMLElement, r: string) => { li.dataset.result = r; li.querySelector('b')!.textContent = w.result[r]; };
  const state = (s: 'idle' | 'no' | 'go', text: string) => { root.dataset.state = s; say.textContent = text; root.dispatchEvent(new CustomEvent('verdict', { bubbles: true })); };
  const enable = (b: HTMLButtonElement, on: boolean, next?: HTMLButtonElement) => { if (!on && document.activeElement === b) next?.focus({ preventScroll: true }); b.disabled = !on; };
  const deliver = () => { ticket++; n = (n + 1) % COMMITS.length; commit.textContent = COMMITS[n]; items.forEach((i) => result(i, 'none')); };

  claim.addEventListener('click', () => {
    claims++;
    if (root.dataset.state === 'go') { say.textContent = w.already; return; }
    ticket++; items.forEach((i) => { if (i.dataset.result === 'run') result(i, 'none'); });
    state('no', claims < 3 ? w.refused : w.again.replace('{n}', String(claims)));
  });
  run.addEventListener('click', async () => {
    const mine = ++ticket; state('idle', on(w.running));
    items.forEach((i) => result(i, 'none')); enable(fix, false, run); enable(edit, false, run);
    for (const [i, li] of items.entries()) {
      result(li, 'run'); await new Promise((r) => setTimeout(r, reduced() ? 0 : 420)); if (mine !== ticket) return;
      result(li, i === 2 && !fixed ? 'fail' : 'pass');
    }
    if (fixed) { enable(edit, true); state('go', on(w.accepted)); }
    else { enable(fix, true); state('no', w.failed); }
  });
  fix.addEventListener('click', () => { fixed = true; deliver(); enable(fix, false, run); state('idle', on(w.fixed)); });
  edit.addEventListener('click', () => { deliver(); enable(edit, false, run); state('no', on(w.edited)); });
}
