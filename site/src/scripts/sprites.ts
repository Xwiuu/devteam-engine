/**
 * The crew, drawn in cells on a 32 x 32 grid. They descend from the engine's own Command Center (a visor on two legs), but no two share a body:
 * outline, eyes, feet and the way of celebrating belong to the role; the hands and the object in front of them say the state.
 * Pure functions, used at build time and in the page.
 */
export const S = 32;
export const ROLES = ['cto', 'pe', 'dev', 'devops', 'qa', 'security', 'release', 'research'] as const;
export const STATES = ['planning', 'coding', 'reviewing', 'testing', 'communicating', 'idle', 'blocked', 'completed'] as const;
export type Role = (typeof ROLES)[number];
export type State = (typeof STATES)[number];
/** 0 off, 1 ink, 2 refusal red. */
export type Bits = Uint8Array;

const HATS: Record<Role, string[]> = {
  cto: ['#    ##    #', '##   ##   ##', '###  ##  ###', '#### ## ####', '############', '############'],
  pe: ['##    ##    ##', ' ##   ##   ## ', '  ##  ##  ##  ', '   ## ## ##   ', '##############', '      ##      '],
  dev: [],
  devops: ['       ##       ', '  #   ####   #  ', ' ##  ######  ## ', '### ######## ###', ' ##  ######  ## ', '  #   ####   #  ', '       ##       '],
  qa: ['         ##', '        ## ', '       ##  ', '##    ##   ', ' ##  ##    ', '  ####     ', '   ##      '], // a tick
  security: ['     ######     ', '   ##########   ', '  ############  ', '  ############  ', '################'],
  release: ['     ##     ', '    ####    ', '    #  #    ', '   ##  ##   ', '   ######   ', '  ########  ', ' ### ## ### '],
  research: ['##          ##', '##    ##    ##', ' ##   ##   ## ', '  ##  ##  ##  ', '   ########   ', '     ####     ', '      ##      '],
};
/** One body each: how far every row stands in from the full width of 18 cells, the feet, and the steps [x, y] of its celebration. */
const BODY: Record<Role, { rows: number[]; feet: 'feet' | 'hem' | 'track' | 'flame'; joy: [number, number][] }> = {
  cto: { rows: [2, 2, 2, 2, 2, 2, 2, 2, 1, 1, 0, 0, 0, 0], feet: 'hem', joy: [[0, 0], [0, 1], [0, 1], [0, 1], [0, 0], [0, 0]] }, // a robe; one grave nod
  pe: { rows: [4, 3, 2, 1, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4], feet: 'feet', joy: [[-1, 0], [-1, 0], [0, 0], [1, 0], [1, 0], [0, 0]] }, // an octagon with glasses; sways
  dev: { rows: Array(14).fill(0), feet: 'feet', joy: [[0, 0], [0, -2], [0, -3], [0, -3], [0, -2], [0, 0], [0, 0], [0, 0]] }, // the plain screen; jumps
  devops: { rows: [-1, -1, -1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], feet: 'track', joy: [[-2, 0], [-1, 0], [0, 0], [1, 0], [2, 0], [2, 0], [1, 0], [0, 0], [-1, 0], [-2, 0]] }, // low, on tracks; drives to and fro
  qa: { rows: [6, 4, 3, 2, 1, 0, 0, 0, 0, 1, 2, 3, 4, 6], feet: 'feet', joy: [[0, 0], [0, -1], [0, 0], [0, -1], [0, 0], [0, 0], [0, 0], [0, 0]] }, // one large eye; two short hops
  security: { rows: [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 2, 3], feet: 'feet', joy: [[0, 0]] }, // a helmet with a slit; does not move
  release: { rows: [3, 3, 3, 3, 3, 3, 3, 3, 2, 1, 0, 0, 0, 2], feet: 'flame', joy: [[0, 1], [0, 1], [0, 0], [0, -1], [0, -2], [0, -2], [0, -1], [0, 0]] }, // a rocket; lifts off, comes back
  research: { rows: [3, 1, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 4, 4], feet: 'feet', joy: [[0, 0], [1, -1], [0, -1], [-1, -1], [0, 0], [0, 0]] }, // a lamp with a monocle; circles
};
const hash = (n: number) => { const x = Math.sin(n * 127.1) * 43758.5453; return x - Math.floor(x); };

export function sprite(role: Role, state: State, f: number, look: [number, number] = [0, 0], b: Bits = new Uint8Array(S * S)): Bits {
  b.fill(0);
  let ox = 0, oy = 0; const { rows, feet, joy } = BODY[role], top = rows.findIndex((v) => v >= 0);
  const px = (x: number, y: number, v = 1) => { x += ox; y += oy; if (x >= 0 && y >= 0 && x < S && y < S) b[y * S + x] = v; };
  const rect = (x: number, y: number, w: number, h: number, v = 1) => { for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) px(x + i, y + j, v); };
  const frame = (x: number, y: number, w: number, h: number, v = 1) => { rect(x, y, w, 1, v); rect(x, y + h - 1, w, 1, v); rect(x, y, 1, h, v); rect(x + w - 1, y, 1, h, v); };
  const stamp = (x: number, y: number, rows: string[], v = 1) => rows.forEach((r, j) => [...r].forEach((c, i) => { if (c !== ' ') px(x + i, y + j, c === '.' ? 0 : v); }));
  const seed = ROLES.indexOf(role) * 7, slow = f >> 2;

  // The whole body moves by whole cells, as a display does.
  if (state === 'completed') [ox, oy] = joy[(f >> (joy.length < 7 ? 1 : 0)) % joy.length];
  else if (state === 'idle') oy = (f + seed) % 24 < 12 ? 0 : 1;
  else if (state === 'blocked') ox = f % 24 < 4 ? (f % 2 ? 1 : -1) : 0;
  else if (state === 'coding') oy = (f + seed) % 8 < 1 ? 1 : 0;

  const solid = role === 'security';
  // Hat
  if (role === 'dev') for (let i = 0; i < 6; i++) { const h = state === 'coding' ? 1 + Math.floor(hash(seed + i * 3.7 + (f >> 1)) * 5) : [1, 2, 4, 4, 2, 1][i]; rect(8 + i * 3 - (i > 2 ? 1 : 0), 8 - h, 2, h); }
  else { const h = HATS[role]; stamp(16 - Math.floor(h[0].length / 2), 8 + top - h.length, h); }
  // Body: a wall two cells thick around an empty face
  const inside = (x: number, y: number) => y >= 0 && y < 14 && rows[y] >= 0 && x >= rows[y] && x < 18 - rows[y];
  for (let y = 0; y < 14; y++) for (let x = 0; x < 18; x++) if (inside(x, y)) px(7 + x, 8 + y, solid || !(inside(x - 2, y) && inside(x + 2, y) && inside(x, y - 2) && inside(x, y + 2)) ? 1 : 0);
  if (rows[top] < 3) [[0, top], [17, top], [0, 13], [17, 13]].forEach(([x, y]) => { if (rows[y] === 0 && !(feet === 'hem' && y === 13)) px(7 + x, 8 + y, 0); });
  if (role === 'cto') rect(15, 18, 2, 2); // the clasp of the robe
  if (role === 'research') rect(13, 19, 6, 1); // the thread of the lamp
  // Eyes
  const ink = solid ? 0 : 1, ex = Math.max(-2, Math.min(2, look[0])), ey = Math.max(-1, Math.min(2, look[1])), blink = (f + seed * 3) % 47 > 44;
  const roam = state === 'planning' ? [1, -1] : state === 'reviewing' ? [[-2, -1, 0, 1, 2, 1, 0, -1][slow % 8], 1] : state === 'coding' || state === 'testing' ? [ex, 1] : [ex, ey];
  const asleep = state === 'idle' && !look[0] && !look[1], half = (v: number) => Math.sign(v);
  /** `w` x `h` cells at rest at x, y; `reach` is how far it can follow the pointer. */
  const eye = (x: number, y: number, w: number, h: number, reach: number, glint = true) => {
    const mid = y + (h >> 1);
    if (state === 'completed') { if (w < 3) { rect(x, mid - 1, w, 1, ink); return; } const up = w > 4 ? -1 : 1; rect(x + 1, mid - up, w - 2, 1, ink); rect(x, mid - (w > 4 ? 1 : 0), 1, 2, ink); rect(x + w - 1, mid - (w > 4 ? 1 : 0), 1, 2, ink); return; }
    if (state === 'blocked') { rect(x, mid - 1, w, 2, 2); return; }
    if (asleep || blink) { rect(x, mid, w, 1, ink); return; }
    const dx = reach > 1 ? roam[0] : half(roam[0]) * reach, dy = reach > 1 ? roam[1] : half(roam[1]) * reach;
    rect(x + dx, y + dy, w, h, ink); if (glint) px(x + dx + w - 2, y + dy + 1, 1 - ink);
  };
  const open = !asleep && !blink && state !== 'blocked' && state !== 'completed';
  switch (role) {
    case 'dev': eye(10, 13, 4, 4, 2); eye(18, 13, 4, 4, 2); break;
    case 'cto': eye(13, 14, 2, 3, 1, false); eye(17, 14, 2, 3, 1, false); if (open) { rect(12, 12, 3, 1); rect(17, 12, 3, 1); } break; // level brows
    case 'pe': [9, 17].forEach((x) => { frame(x, 12, 6, 6); [[0, 0], [5, 0], [0, 5], [5, 5]].forEach(([a, c]) => px(x + a, 12 + c, 0)); eye(x + 2, 14, 2, 2, 1, false); }); rect(15, 14, 2, 1); break;
    case 'devops': eye(11, 15, 3, 3, 1, false); eye(18, 15, 3, 3, 1, false); break;
    case 'qa': { eye(12, 12, 8, 7, 1, false); if (open) { const x = 12 + half(roam[0]), y = 12 + half(roam[1]); [[0, 0], [7, 0], [0, 6], [7, 6]].forEach(([a, c]) => px(x + a, y + c, 0)); rect(x + 4, y + 1, 2, 2, 0); } break; }
    case 'security': if (open) { rect(9, 13, 14, 4, 0); rect(14 + roam[0] * 2, 14, 4, 2); } else { eye(10, 13, 4, 4, 0); eye(18, 13, 4, 4, 0); } break;
    case 'release': eye(13, 12, 2, 4, 1, false); eye(17, 12, 2, 4, 1, false); break;
    case 'research': { const x = 10; frame(x, 11, 7, 7); [[0, 0], [6, 0], [0, 6], [6, 6]].forEach(([a, c]) => px(x + a, 11 + c, 0)); eye(x + 2, 13, 3, 3, 1, false); eye(18, 14, 2, 2, 1, false); break; }
  }
  // Feet
  const busy = state === 'coding' || state === 'testing' || state === 'reviewing';
  if (feet === 'track') { rect(8, 22, 16, 1); if (!busy) { rect(8, 24, 16, 1); px(7, 23); px(24, 23); } for (let i = 0; i < 4; i++) px(9 + i * 4 + ((state === 'completed' ? f : 0) % 4), 23); }
  else if (feet === 'flame') { const lit = state === 'idle' || state === 'blocked' ? 0 : 1 + (f % 3); rect(12, 22, 8, 1); if (lit && !busy) { rect(14, 23, 4, lit > 1 ? 2 : 1); if (lit > 2) rect(15, 25, 2, 1); } else if (!lit) { rect(9, 22, 2, 3); rect(21, 22, 2, 3); } }
  else if (feet === 'hem') { if (!busy) rect(6, 22, 20, 1); }
  else { rect(11, 22, 2, 2); rect(19, 22, 2, 2); if (!busy) { rect(10, 24, 4, 1); rect(18, 24, 4, 1); } }
  // Arms: a narrow body reaches out to where its hands are
  const arm = (y: number, left = true, right = true) => { const at = (x: number) => b[(y + oy) * S + x + ox]; if (left) for (let x = 7; x < 14 && !at(x); x++) rect(x, y, 1, 2); if (right) for (let x = 24; x > 17 && !at(x); x--) rect(x, y, 1, 2); };
  if (state === 'planning') arm(15, true, false), arm(12, false); else if (state === 'coding') arm(17); else if (state === 'testing') arm(16, false); else if (state === 'communicating') arm(15); else if (state === 'completed') arm(15);

  const jy = oy; // what the hands hold does not follow the body
  switch (state) {
    case 'planning': { // a branch graph grows beside the head
      ox = 0; rect(4, 15, 3, 2); rect(25, 12, 2, 2); const k = (f >> 2) % 9;
      if (k > 0) rect(27, 9, 2, 2); if (k > 1) { rect(28, 6, 1, 3); rect(27, 4, 2, 2); } if (k > 3) { px(29, 7); px(30, 6); rect(30, 2, 2, 2); } if (k > 5) { px(26, 7); px(25, 6); rect(24, 2, 2, 2); } break; }
    case 'coding': { // two hands on a keyboard, lines of code to the right
      const l = f % 4 < 2; rect(5, 17, 2, l ? 8 : 6); rect(25, 17, 2, l ? 6 : 8); oy = 0; frame(3, 25, 26, 6); for (let i = 0; i < 11; i++) if (hash(i + (f >> 1)) > .35) rect(5 + i * 2, 27, 1, 1); for (let i = 0; i < 11; i++) if (hash(i * 2 + (f >> 1)) > .5) rect(5 + i * 2, 29, 1, 1);
      break; }
    case 'reviewing': { // a page, and a glass that reads it line by line
      oy = 0; const x = [4, 8, 12, 16, 20, 16, 12, 8][slow % 8]; for (let j = 0; j < 3; j++) rect(4, 26 + j * 2, 14 + Math.floor(hash(j + 3) * 9), 1);
      frame(x, 23, 8, 8); rect(x + 1, 24, 6, 6, 0); [[0, 0], [7, 0], [0, 7], [7, 7]].forEach(([a, c]) => px(x + a, 23 + c, 0)); rect(x + 2, 26, 4, 1); rect(x + 2, 28, 3, 1); px(x + 8, 30); px(x + 9, 31); break; }
    case 'testing': { // three lamps, lit in order by a lever
      oy = 0; const k = (f >> 2) % 6; for (let i = 0; i < 3; i++) { const x = 4 + i * 7; frame(x, 26, 5, 5); if (k > i) rect(x + 1, 27, 3, 3); }
      const d = f % 4 < 2 && k < 3; rect(25, 16, 2, 2); rect(27, d ? 18 : 14, 2, d ? 12 : 16); rect(26, d ? 17 : 12, 4, 3); rect(25, 30, 6, 1); break; }
    case 'communicating': { // an envelope leaves the hand
      const k = f % 14; rect(4, 16, 3, 2); rect(25, 15, 3, 2); oy = 0; const y = 12 - Math.min(9, k), x = 23; frame(x, y, 9, 6); px(x + 2, y + 1); px(x + 3, y + 2); px(x + 4, y + 3); px(x + 5, y + 2); px(x + 6, y + 1);
      if (k > 3) { rect(1, 9, 1, 4); if (k > 6) rect(0, 7, 1, 1), rect(3, 10, 1, 2); } break; }
    case 'idle': { oy = 0; if (look[0] || look[1]) break; const k = (f >> 3) % 4; if (k > 0) stamp(26, 7, ['###', ' # ', '###']); if (k > 1) stamp(27, 1, ['#####', '   # ', '  #  ', ' #   ', '#####']); break; }
    case 'blocked': { ox = 0; oy = 0; rect(27, 2, 3, 6, 2); rect(27, 9, 3, 3, 2); rect(1, 26, 30, 4, 2); for (let i = 0; i < 30; i++) for (let j = 0; j < 4; j++) if ((i + j) % 8 < 4) px(1 + i, 26 + j, 0); rect(1, 25, 30, 1, 2); rect(1, 30, 30, 1, 2); break; }
    case 'completed': { rect(4, 11, 2, 5); rect(5, 15, 2, 2); rect(26, 11, 2, 5); rect(25, 15, 2, 2); oy = 0; const k = (f >> 1) % 6; const s = (x: number, y: number, r: number) => { px(x, y); if (r) { px(x - 1, y); px(x + 1, y); px(x, y - 1); px(x, y + 1); } }; s(2, 6, k % 2); s(29, 4, (k + 1) % 2); s(29, 21, k % 3 ? 0 : 1); s(2, 20, k % 3 ? 1 : 0); break; }
  }
  oy = jy; return b;
}

/** The same cells as one SVG path per colour, for the page without script. */
export function svgPath(b: Bits, v: number): string {
  let d = '';
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) if (b[y * S + x] === v) d += `M${x} ${y}h.86v.86h-.86z`;
  return d;
}
