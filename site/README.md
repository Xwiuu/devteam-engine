# DEVTEAM ENGINE site

Static, bilingual landing page for the experimental release 3.0.0rc10. Astro, TypeScript, GSAP and Lenis. It is separate from the engine and uses nothing from it at run time.

```sh
npm ci
npm run dev        # development
npm run build      # type check, then dist/
npm run preview    # serves dist/ at http://localhost:4321/devteam-engine/
```

Checks, with the preview running and Google Chrome installed: `node qa/check.mjs` (also with `BROWSER=firefox`), `python3 qa/webkit.py`, `node qa/vitals.mjs`, `node qa/lighthouse.mjs`, `node qa/shots.mjs`. `node qa/dist.mjs` checks the built package alone.

The build is for https://xwiuu.github.io/devteam-engine/. Set `SITE_URL`, path included, for another address. Publishing steps: `docs/06-publish.md`.

- `src/i18n`: every word, in English and Brazilian Portuguese. Routes: `/` and `/pt-br/`, one shared page in `src/components/Page.astro`.
- `src/scripts`: `sprites` (the crew, cell by cell), `display` (the liquid-crystal screen all scenes draw on), `loom` (hero, WebGL), `crew`, `story`, `doorway`, `glass` (scenes), `motion`, `gate`, `player`.
- `tools`: `stills.mjs` draws the still images from the page; the others rebuild the Command Center recordings.
- `docs`: research, art direction, assets and licences, QA results (in Portuguese).
