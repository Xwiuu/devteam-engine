// Is dist/ ready for its address? Every internal URL must stay under the base path and exist; nothing personal may be in it. usage: node qa/dist.mjs
import fs from 'node:fs'; import path from 'node:path'; import os from 'node:os';
const site = new URL(process.env.SITE_URL || 'https://xwiuu.github.io/devteam-engine/'), base = site.pathname.replace(/\/?$/, '/');
const files = fs.readdirSync('dist', { recursive: true, withFileTypes: true }).filter((f) => f.isFile()).map((f) => path.relative('dist', path.join(f.parentPath, f.name)));
const bad = [], urls = new Set(), used = new Set(['index.html', '404.html', '.nojekyll']);
if (!files.includes('.nojekyll')) bad.push('.nojekyll is missing: GitHub Pages would leave out _astro');
const visit = (raw, from) => {
  const u = new URL(raw, new URL(from.replace(/index\.html$/, ''), site)); if (u.origin !== site.origin) return urls.add(u.href);
  if (!u.pathname.startsWith(base)) return bad.push(`${from}: ${raw} leaves ${base}`);
  const f = decodeURIComponent(u.pathname.slice(base.length)) || 'index.html', g = f.endsWith('/') ? f + 'index.html' : f; return seen(raw, from, g);
};
function seen(raw, from, f) { if (!files.includes(f)) return bad.push(`${from}: ${raw} does not exist`); used.add(f);
}
for (const f of files.filter((f) => /\.(html|css|js)$/.test(f))) {
  const s = fs.readFileSync(`dist/${f}`, 'utf8');
  if (f.endsWith('.js')) { for (const [, u] of s.matchAll(/import\(["'`](\.[^"'`]+)["'`]\)/g)) visit(u, f); if (/["'`]\/(art|fonts|data)\//.test(s)) bad.push(`${f}: absolute path without the base`); continue; }
  for (const [, u] of s.matchAll(/(?:src|href|data-wide|data-tall|content)="((?:https?:|\/|\.)[^"]+)"/g)) visit(u.replaceAll('&amp;', '&'), f);
  for (const [, set] of s.matchAll(/srcset="([^"]+)"/g)) set.split(',').forEach((x) => visit(x.trim().split(' ')[0], f));
  for (const [, u] of s.matchAll(/url\(["']?([^"')]+)/g)) if (!u.startsWith('data:')) visit(u, f);
  for (const [, id] of s.matchAll(/href="#([^"]+)"/g)) if (id !== 'top' && !s.includes(`id="${id}"`)) bad.push(`${f}: #${id} has no target`);
}
for (const n of ['wide', 'narrow']) visit(`${base}data/tui-${n}.json`, 'index.html');
const personal = [os.homedir(), `/${os.userInfo().username}/`, os.hostname().length > 3 ? os.hostname() : null].filter(Boolean);
for (const f of files) { const s = fs.readFileSync(`dist/${f}`, 'latin1'); for (const x of personal) if (s.includes(x)) bad.push(`${f}: names this machine or its user`); if (/\.(html|js|json|css|svg)$/.test(f) && /[\w.+-]+@(gmail|hotmail|outlook|yahoo|icloud)\.com|sk-ant-|gh[pousr]_\w{20}/.test(s)) bad.push(`${f}: an e-mail or a credential`); }
for (const u of urls) { const r = await fetch(u, { headers: { 'user-agent': 'link-check' } }).catch((e) => ({ status: e.message })); if (!r.ok) bad.push(`${u}: ${r.status}`); }
const size = files.reduce((n, f) => n + fs.statSync(`dist/${f}`).size, 0);
console.log(`${site.href}: ${files.length} files, ${(size / 1e6).toFixed(2)} MB, ${used.size} reached, ${urls.size} external addresses`); console.log('not linked:', files.filter((f) => !used.has(f)).join(', ') || 'none');
console.log(bad.length ? 'FAIL\n  ' + bad.join('\n  ') : 'PASS'); process.exit(bad.length ? 1 : 0);
