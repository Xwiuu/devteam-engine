# Recursos e licenças

## Arte
Toda a arte da página é original e feita por código neste repositório. Nenhuma imagem de terceiros é servida; as quatro fotografias da versão anterior e seus arquivos derivados saíram (continuam no histórico do Git e na versão publicada até a troca).

| Recurso | Origem | Direitos |
|---|---|---|
| Hero ("tear"), `src/scripts/loom.ts` | WebGL escrito para este site; os caracteres vêm da fonte DTE Terminal | do projeto, Apache-2.0 |
| Personagens, `src/scripts/sprites.ts` | Desenhados célula a célula. Os chapéus partem dos rostos do Command Center (`rust/tui/src/sprites.rs`, do próprio projeto). O chapéu do Research Lead (antena) foi criado aqui: o Command Center não tem um | do projeto, Apache-2.0 |
| Missão, portão, salas de vidro, transições: `story.ts`, `doorway.ts`, `glass.ts`, `crew.ts` | Canvas 2D escrito para este site | do projeto, Apache-2.0 |
| `public/art/loom-*.webp`, `social-*.png`, `favicon.svg` | Capturas da própria página e desenho gerado por `tools/stills.mjs` | do projeto, Apache-2.0 |

Referências consultadas, só como estudo; nenhum código, layout ou recurso foi copiado: Modus (fórum do Three.js), "ASCII rendering" de Alex Harri, artigo da Codrops sobre ASCII por forma, play.ertdfgcvb.xyz, o relato do banner do GitHub Copilot CLI, learnGitBranching. Como já existe quem faça "caracteres que reagem ao mouse", a ideia aqui é outra: só reage o que não foi verificado.

## Fontes
| Arquivo | Origem | Licença |
|---|---|---|
| `format-1452.woff2` | Format 1452, Frank Adebiaye, Velvetyne | SIL OFL 1.1, `OFL-Format-1452.txt` |
| `b612-latin-*.woff2` | B612, pacote `@fontsource/b612` 6.0.0 | SIL OFL 1.1, `OFL-B612.txt` |
| `dte-terminal.woff2` | Recorte de Adwaita Mono, renomeado, com um envelope (✉) desenhado para este site | SIL OFL 1.1, `OFL-Adwaita-Mono.txt` |

## Command Center
`public/data/tui-*.json` são gravações do binário publicado na 3.0.0rc10 rodando `dte tui --demo` (`tools/record.py`, depois `tools/tui.py`). A simulação e seus números vêm do próprio programa. Só as cores do terminal foram trocadas pelas do site.

## Bibliotecas
| Pacote | Licença |
|---|---|
| gsap 3.15.1 (ScrollTrigger, SplitText) | Standard "no charge", https://gsap.com/standard-license |
| lenis 1.3.32 | MIT |
| astro 7.5.6 (build) | MIT |
| playwright, lighthouse (testes) | Apache-2.0 |
| axe-core (testes) | MPL-2.0 |

Overrides de build (`package.json`): css-select 7.0.0 (BSD-2-Clause), css-what 8.1.0 (BSD-2-Clause), domutils 4.1.2 (BSD-2-Clause).
