// Draws the images of the GitHub README from the same cells, fonts and recordings as the page.
// usage: node tools/github.mjs OUT_DIR      needs Google Chrome, ffmpeg and ImageMagick
import { chromium } from 'playwright'; import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'; import { execFileSync } from 'node:child_process';
import { sprite, ROLES } from '../src/scripts/sprites.ts'; import { rowHtml, frameRows } from '../src/scripts/terminal.ts';
const out = path.resolve(process.argv[2]), tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'dte-art-')); fs.mkdirSync(out, { recursive: true });
const font = (f) => `url(data:font/woff2;base64,${fs.readFileSync(`public/fonts/${f}.woff2`, 'base64')})`;
const CSS = `@font-face{font-family:F;src:${font('format-1452')};ascent-override:84%;descent-override:24%}@font-face{font-family:B;src:${font('b612-latin-400-normal')}}@font-face{font-family:B;font-weight:700;src:${font('b612-latin-700-normal')}}@font-face{font-family:T;src:${font('dte-terminal')}}*{margin:0;box-sizing:border-box}body{background:#a9bfae;color:#0e1310;overflow:hidden}`;
const b = await chromium.launch({ channel: 'chrome' });
const bits = (...a) => Array.from(sprite(...a));

/** The line: loose characters, whoever is at work on it, the gate, and one straight commit. */
async function scene(file, w, h, line, title, words) {
  const p = await b.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 2 });
  const cast = [['cto', 'planning', [1, 0], 17], ['pe', 'reviewing', [0, 0], 13], ['dev', 'coding', [0, 1], 6], ['dev', 'coding', [0, 1], 11], ['dev', 'communicating', [1, 0], 4], ['devops', 'testing', [0, 1], 9], ['qa', 'testing', [0, 1], 12], ['security', 'idle', [2, 0], 8]].map(([r, s, l, f]) => bits(r, s, f, l));
  await p.setContent(`<style>${CSS}h1{position:absolute;left:${title.x}px;top:${title.y}px;font:400 ${title.size}px/.9 F;letter-spacing:-.005em;white-space:nowrap}p{position:absolute;left:${words.x}px;top:${words.y}px;font:400 ${words.size}px/1.4 B;width:${words.w}px}canvas{position:absolute;inset:0;width:100%;height:100%}</style><canvas></canvas><h1>DEVTEAM ENGINE</h1><p>${words.text}</p>`);
  await p.evaluate(() => Promise.all(['F', 'B', 'T'].map((f) => document.fonts.load(`20px ${f}`))));
  await p.evaluate(({ w, h, line, cast }) => {
    const c = document.querySelector('canvas'); c.width = w * 2; c.height = h * 2; const x = c.getContext('2d'); x.scale(2, 2);
    const rnd = (n) => { const v = Math.sin(n * 127.1) * 43758.5453; return v - Math.floor(v); }, INK = '#0e1310', G = '{}()<>=+-*/;:_.,|&!?#%$ghijklmnopqrstuvwxyz[]@~';
    x.fillStyle = 'rgba(14,19,16,.035)'; for (let j = 0; j < h; j += 5) for (let i = 0; i < w; i += 5) x.fillRect(i, j, 4, 4); // the unlit cells
    const y = line.y, gate = line.gate, step = line.cell * .62, rows = 5, lh = line.cell * 1.04; x.font = `${line.cell}px T`; x.textAlign = 'center'; x.textBaseline = 'middle';
    for (let i = 0, X = 0; X < w; X += step, i++) for (let r = 0; r < rows; r++) {
      const past = X > gate + 14, near = Math.max(0, 1 - Math.abs(X - gate * .47) / (gate * .5)), n = i * 13 + r * 7 + 3; if (!past && X > gate - 12) continue;
      if (past) { x.globalAlpha = .95; x.fillStyle = INK; x.fillText(Math.floor(rnd(n) * 16).toString(16), X, y + (r - 2) * lh); continue; }
      const loose = near * (.4 + rnd(n * 3)); x.globalAlpha = .28 + .6 * rnd(n * 5); x.fillStyle = INK;
      x.fillText(G[Math.floor(rnd(n * 2) * G.length)], X + (rnd(n * 7) - .5) * 10 * loose, y + (r - 2) * lh * (1 + near * .55) + (rnd(n * 11) - .5) * 20 * loose);
    }
    x.globalAlpha = 1; x.fillStyle = '#a82613'; for (let i = 0; i < 16; i++) { const f = rnd(i * 5 + 1); x.globalAlpha = 1 - f * .75; x.fillText(G[Math.floor(rnd(i * 9) * G.length)], gate - 16 - f * 62 - rnd(i) * 16, y + 34 + f * f * (h - y - 46)); } // what the gate drops
    x.globalAlpha = 1; x.fillStyle = INK; for (const dx of [-6, 6]) for (let j = line.top; j < h; j += 9) if (Math.abs(j + 4 - y) > lh * 2.9) x.fillRect(gate + dx - 4, j, 8, 7);
    const k = line.k; cast.forEach((bits, i) => { const cx = Math.round(line.from + i * line.gap), by = Math.round(line.feet);
      x.fillStyle = '#a9bfae'; for (let j = 0; j < 32; j++) { let a = -1, z = -1; for (let q = 0; q < 32; q++) if (bits[j * 32 + q]) { if (a < 0) a = q; z = q; } if (a >= 0) x.fillRect(cx + (a - 16) * k - 2, by + (j - 31) * k - 2, (z - a + 1) * k + 4, k + 4); }
      for (const [dx, dy, al] of [[k * .8, k * 1.1, .16], [0, 0, 1]]) { x.globalAlpha = al; for (let j = 0; j < 32; j++) for (let q = 0; q < 32; q++) { const v = bits[j * 32 + q]; if (!v) continue; x.fillStyle = v === 2 ? '#a82613' : INK; x.fillRect(cx + (q - 16) * k + dx, by + (j - 31) * k + dy, k - .5, k - .5); } } x.globalAlpha = 1; });
  }, { w, h, line, cast });
  await p.screenshot({ path: `${tmp}/a.png` }); execFileSync('magick', [`${tmp}/a.png`, '-colors', '96', '-define', 'png:compression-level=9', `${out}/${file}`]); await p.close();
}
for (const [l, text] of [['', 'An agent saying “done” proves nothing.<br><b>The controller tests the exact commit itself.</b>'], ['.pt-BR', 'Um agente dizer “pronto” não prova nada.<br><b>O próprio controlador testa o commit exato.</b>']])
  await scene(`banner${l}.png`, 1280, 430, { y: 346, gate: 1030, top: 196, cell: 13, k: 3, from: 92, gap: 119, feet: 318 }, { x: 36, y: 30, size: 104 }, { x: 822, y: 46, w: 430, size: 19, text });
await scene('social-preview.png', 1280, 640, { y: 520, gate: 1030, top: 330, cell: 15, k: 3, from: 92, gap: 119, feet: 486 }, { x: 56, y: 62, size: 150 }, { x: 62, y: 228, w: 900, size: 28, text: 'A team of coding agents in your own repository.<br><b>“Done” proves nothing. The commit has to pass.</b>' });

/** Frames to a GIF with one palette. */
const gif = (file, fps, colors) => execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-framerate', String(fps), '-i', `${tmp}/f%04d.png`, '-filter_complex', `split[a][b];[a]palettegen=max_colors=${colors}:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle`, `${out}/${file}`]);
const clear = () => fs.readdirSync(tmp).filter((f) => f.startsWith('f')).forEach((f) => fs.rmSync(`${tmp}/${f}`));
{ // the crew, each at its own work
  const names = ['CTO', 'Principal Engineer', 'Developer', 'DevOps', 'QA', 'Security', 'Release', 'Research Lead'], doing = ['planning', 'reviewing', 'coding', 'testing', 'testing', 'testing', 'completed', 'communicating'], W = 1200, H = 208, k = 4;
  const p = await b.newPage({ viewport: { width: W, height: H } }); await p.setContent(`<style>${CSS}body{background:#0b0f0d}canvas{display:block}</style><canvas width=${W} height=${H}></canvas>`); await p.evaluate(() => document.fonts.load('15px B'));
  for (let f = 0; f < 48; f++) { await p.evaluate(({ all, names, W, H, k }) => { const x = document.querySelector('canvas').getContext('2d'); x.fillStyle = '#0b0f0d'; x.fillRect(0, 0, W, H); all.forEach((b, i) => { const cx = Math.round((i + .5) * W / 8); for (let j = 0; j < 32; j++) for (let q = 0; q < 32; q++) if (b[j * 32 + q]) { x.fillStyle = b[j * 32 + q] === 2 ? '#ee6a50' : '#eef2ea'; x.fillRect(cx + (q - 16) * k, 20 + j * k, k - 1, k - 1); } x.fillStyle = '#a3b0a6'; x.font = '14px B'; x.textAlign = 'center'; x.fillText(names[i], cx, 184); }); }, { all: ROLES.map((r, i) => bits(r, doing[i], f)), names, W, H, k }); await p.screenshot({ path: `${tmp}/f${String(f).padStart(4, '0')}.png` }); }
  await p.close(); gif('crew.gif', 8, 16); clear();
}
{ // the Command Center: a first use, then the recording of `dte tui --demo`, played at twice their speed
  const r = JSON.parse(fs.readFileSync('public/data/tui-wide.json', 'utf8')), fs_ = 13, W = Math.ceil(r.cols * fs_ * .6) + 24, H = Math.ceil(r.lines * fs_ * 1.22) + 24;
  const p = await b.newPage({ viewport: { width: W, height: H } }); await p.setContent(`<style>${CSS}body{background:#000;padding:12px}pre{font:${fs_}px/1.22 T;color:#d8ded7}</style><pre></pre>`); await p.evaluate(() => document.fonts.load('13px T'));
  const w = await p.evaluate(() => { const s = document.createElement('span'); s.textContent = '0'.repeat(100); document.querySelector('pre').append(s); return s.getBoundingClientRect().width / 100; }); await p.setViewportSize({ width: Math.ceil(w * r.cols) + 24, height: H });
  const show = [['s', 0, r.screens.s.frames.length], ['1', 26, 46], ['2', 46, 56], ['3', 56, 66], ['4', 66, 74], ['8', 74, 82], ['1', 82, 116], ['1', 10, 26]]; let n = 0;
  for (const [s, a, z] of show) for (let f = a; f < z; f++) { await p.evaluate((h) => { document.querySelector('pre').innerHTML = h; }, frameRows(r, s, f).map((i) => rowHtml(r, i)).join('\n')); await p.screenshot({ path: `${tmp}/f${String(n++).padStart(4, '0')}.png` }); }
  await p.close(); gif('demo.gif', 4, 24);
}
await b.close(); fs.rmSync(tmp, { recursive: true }); for (const f of fs.readdirSync(out)) console.log(f, fs.statSync(`${out}/${f}`).size);
