import { defineConfig } from 'astro/config';
// Static output for GitHub Pages: https://xwiuu.github.io/devteam-engine/
// For another address set SITE_URL, path included: SITE_URL=https://example.com/ npm run build
const address = new URL(process.env.SITE_URL || 'https://xwiuu.github.io/devteam-engine/');
export default defineConfig({ site: address.origin, base: address.pathname.replace(/\/?$/, '/'), devToolbar: { enabled: false }, build: { inlineStylesheets: 'always' } });
