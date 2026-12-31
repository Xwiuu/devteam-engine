// Three Lighthouse runs per form factor, one after the other; prints the medians. usage: node qa/lighthouse.mjs [mobile|desktop] [pt-br/]
import { execFileSync } from 'node:child_process'; import fs from 'node:fs';
for (const f of process.argv[2] ? [process.argv[2]] : ['mobile', 'desktop']) {
  const runs = [1, 2, 3].map((i) => { const o = `qa/out/lh-${f}${process.argv[3] ? '-pt' : ''}-${i}.json`; execFileSync('npx', ['lighthouse', (process.env.PREVIEW || 'http://localhost:4321/devteam-engine/') + (process.argv[3] ?? ''), '--quiet', '--output=json', `--output-path=${o}`, '--chrome-flags=--headless=new --use-angle=gl-egl --ignore-gpu-blocklist --lang=en-US', ...(f === 'desktop' ? ['--preset=desktop'] : [])], { stdio: 'ignore', env: { ...process.env, LANGUAGE: 'en_US', LC_ALL: 'en_US.UTF-8' } /* else the root address leads to the language of this machine */ }); return JSON.parse(fs.readFileSync(o)); });
  const med = (g) => runs.map(g).sort((a, b) => a - b)[1];
  console.log(f, Object.keys(runs[0].categories).map((c) => `${c} ${Math.round(med((r) => r.categories[c].score) * 100)}`).join(', '));
  console.log('  ', [['LCP ms', 'largest-contentful-paint'], ['FCP ms', 'first-contentful-paint'], ['TBT ms', 'total-blocking-time'], ['CLS', 'cumulative-layout-shift'], ['bytes', 'total-byte-weight']].map(([n, a]) => `${n} ${+med((r) => r.audits[a].numericValue).toFixed(3)}`).join(', '));
  console.log('   below 1:', Object.values(runs[2].audits).filter((a) => a.score !== null && a.score < 1).map((a) => `${a.id}${a.displayValue ? ` (${a.displayValue})` : ''}`).join(', ') || 'none');
}
