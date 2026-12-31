# WEB-S00: pesquisa e skills

Rótulos: **[medido]** visto por mim no navegador ou na ferramenta; **[lido]** documento ou transcrição; **[limite]** o que não foi possível.

## Skills
Instaladas em `.claude/skills/` deste worktree. O `.gitignore` do projeto exclui `.claude/`, então elas não vão no commit.

| Skill | Origem | Commit |
|---|---|---|
| choreograph | https://github.com/emilkowalski/skills | 3ee2f065beba5b627beba0217d79d17b9c2a8423 |
| animation-vocabulary | https://github.com/emilkowalski/skills | 3ee2f065beba5b627beba0217d79d17b9c2a8423 |
| cinematic-gsap-lenis-motion-system | https://github.com/mengto/skills | e822e1e038c94172ed35ecf986c81249795bb7a8 |
| build-awwwards-quality-sites | https://github.com/mengto/skills | e822e1e038c94172ed35ecf986c81249795bb7a8 |
| humanize-ui | https://github.com/umitkaanusta/humanize-ui | 29f3eb9dc093068782948ac9f07ac6fbeba4f8a9 |
| frontend-design | https://github.com/anthropics/skills | 719bc4d770751e89b8937629f83a2f87bcdef070 |
| awwwards-web-design | https://github.com/owenisas/awwwards-web-design | 454614764cab3dac18e6165a5eb3ef067659c2cd |

- **[lido]** Os sete `SKILL.md` por inteiro, mais as receitas de `choreograph`, os briefs de `humanize-ui`, as referências de `mengto` e, de `awwwards-web-design`, directions, motion, quality-gates, typography, layout e interaction.
- **[limite]** Não li por inteiro, de `awwwards-web-design`: casebook, webgl-3d, color, imagery, content-voice, jury-lens e o código das receitas.
- **Executáveis:** só `awwwards-web-design` traz programas (9 scripts Python, dois deles com `subprocess`). Não os auditei e **não os instalei**; também ficaram fora os dados de pesquisa e as demos.
- **Licenças:** MIT, exceto `frontend-design`, que é Apache 2.0.

## Vídeo de referência
"A Psicologia de um Site Premium", Gustavo Campelo, 16:20. **[lido]** transcrição automática completa; **[medido]** seis quadros amostrados. É um vídeo sobre credibilidade visual, não um tutorial de animação.

| O que o vídeo defende | Aplicação aqui |
|---|---|
| A opinião sobre um site se forma em 50 ms (ele cita um estudo de 2006, que não verifiquei) e contamina o juízo sobre a empresa (efeito halo) | Título e fotografia dizem a tese na primeira tela, sem tela de carregamento |
| Clareza: tirar texto e cartões; um assunto por tela | Uma ideia por seção; nenhum cartão na página |
| Detalhes pequenos somados: entrada suave, retorno imediato, erro que diz o que fazer | O portão explica cada recusa; copiar, tocar e pausar respondem em palavras |
| Primeiro funcional, depois animado; menos movimento em aparelho fraco | A página funciona sem JavaScript; o movimento é um arquivo separado |
| Identidade contra a "cara de IA" | Ver `02-art-direction.md` |

Técnicas visíveis nos exemplos dele: tipografia grande com subtítulo curto (Apple), produto isolado com configuração direta e fundo desfocado (moto elétrica), deslocamento leve de objetos no scroll.

## Referências comparadas
| Referência | O que faz **[medido]** | Decisão |
|---|---|---|
| Linear | Quase preto, Inter, linhas finas para um fluxo | Evitar a semelhança: fundo verde-painel e grafo de Git real |
| Resend | Preto, serifa enorme com degradê | Evitar |
| GSAP | Creme sobre preto, formas lúdicas, muito movimento | Aproveitar só o princípio de movimento contínuo com o scroll |
| Lenis | Condensada gigante, mudança de cor entre seções | Princípio: a cor da seção como narrativa |
| Awwwards | Grade de vencedores e páginas de marcação | Princípio: uma ideia assinada por site, repetida com variação |
| Codrops | Artigos sobre tipografia no scroll e grade fixa | **[limite]** a página serviu verificação de robô; usei só títulos e resumos da busca |
| Active Theory | - | **[limite]** recusou o navegador headless; não contornei |

Nenhum código, layout ou recurso dessas páginas foi copiado.

## Princípios adotados
1. Uma ideia só: **o que é afirmado é grosseiro; o que é verificado é nítido.**
2. O movimento mostra um estado (desenhar, revelar, recusar). Nada se move por enfeite, e nada roda quando nada muda.
3. O scroll é do visitante: sem fixação por script e sem captura da roda.
4. Limites e falhas têm o mesmo tamanho que as qualidades.
