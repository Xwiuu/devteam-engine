# Publicação no GitHub Pages

**Publicado em 2026-12-31** com estes passos, após a aprovação visual do CTO: a primeira versão e, no mesmo dia, a DTE-WEB-02. O link do website no repositório aponta para a página.

- Endereço: `https://xwiuu.github.io/devteam-engine/`. O caminho base vem de `astro.config.mjs`.
- Outro endereço: `SITE_URL=https://exemplo.com/ npm run build` (com o caminho, se houver) e o mesmo `SITE_URL` em `node qa/dist.mjs`.
- Forma: um branch `gh-pages` no repositório público, só com o conteúdo de `dist/`. O `main`, a tag e a release não mudam, e nenhum workflow é necessário. O branch não contém `.github`, então a CI do motor não roda nele.

## Passos
```sh
# 1. Construir e conferir (em site/)
npm ci && npm run build && node qa/dist.mjs

# 2. Um commit novo sobre o que está no ar, sem force push (autor sem e-mail pessoal)
out=$(mktemp -d) && git clone -q --single-branch -b gh-pages https://github.com/Xwiuu/devteam-engine.git "$out"
git -C "$out" rm -rq . && cp -r dist/. "$out" && git -C "$out" add -A
git -C "$out" -c user.name=Xwiuu -c user.email=201001197+Xwiuu@users.noreply.github.com commit -m "site: nova versão"
git -C "$out" push origin gh-pages

# 3. Ligar o Pages nesse branch
gh api -X POST repos/Xwiuu/devteam-engine/pages -f 'source[branch]=gh-pages' -f 'source[path]=/'

# 4. Conferir no ar (em site/)
export PREVIEW=https://xwiuu.github.io/devteam-engine/
node qa/check.mjs && BROWSER=firefox node qa/check.mjs && node qa/lighthouse.mjs
python3 qa/webkit.py $PREVIEW
```
O passo 3 só é necessário na primeira vez.

**Voltar atrás.** `git revert <commit>` no `gh-pages` e push normal. A primeira versão também está no branch `gh-pages-rollback-v1` (`c15a27a`).

**Código-fonte.** Branch `web-02` no repositório público: a `main` pública mais a pasta `site/`. O histórico local do motor não é enviado.

## Observação
O comando do passo 3 respondeu `unexpected end of JSON input` com `--jq`, e o Pages ficou ativo mesmo assim. Confira com `gh api repos/Xwiuu/devteam-engine/pages` antes de repetir.
