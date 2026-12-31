# Direção de arte (DTE-WEB-02)

**Conceito.** A página é o mostrador de cristal líquido de um instrumento: células de tinta sobre verde-painel, com as células apagadas ainda visíveis e uma sombra que se desloca com o ponteiro. Um mostrador só diz o que mediu, e essa é a tese do produto.

**Ideia do hero: o ponteiro é a dúvida.** Um fio de caracteres entra, abre-se em seis e passa por um portão. Posição e velocidade do ponteiro soltam só o que ainda não foi verificado. O portão é uma parede para esses caracteres. Do outro lado, os caracteres viram dígitos de hash e nada se move. A palavra "pronto" do título também balança, presa por um só prego.

| Decisão | Escolha | Motivo |
|---|---|---|
| Fundos | Verde-painel `#a9bfae`, esmalte `#eef2ea`, ardósia `#0b0f0d` | Mantidos da versão 1; alternam impacto e descanso |
| Vermelho | Só em "não" | A cor é informação, sempre ao lado de uma palavra ou forma |
| Tipos | Format 1452, B612, DTE Terminal | Identidade editorial mantida |
| Equipe | Oito personagens em grade de 32 × 32, oito estados | Descendem dos rostos do Command Center, cada um com corpo próprio (abaixo) |
| WebGL | Só no hero, com pontos em WebGL puro | Milhares de caracteres por quadro; as outras cenas cabem em Canvas 2D. Three.js não traria ganho |

## Equipe
Regra: tirando o chapéu e o objeto na mão, cada papel ainda se reconhece. O par mais parecido difere em 60 de 352 células, e um teste cobra pelo menos 30.

| Papel | Corpo | Olhos | Base | Ao concluir |
|---|---|---|---|---|
| CTO | manto com fecho | pequenos, sob sobrancelhas retas | barra do manto | um aceno contido |
| Principal Engineer | octógono | óculos | pés | balança |
| Developer | tela quadrada, cabelo que se mexe ao programar | grandes | pés | pula alto |
| DevOps | baixo e largo | miúdos | esteira | anda de um lado para o outro |
| QA | redondo, um visto na cabeça | um só, enorme | pés | dois saltinhos |
| Security | elmo maciço | uma fresta com a pupila que corre | pés | não se mexe |
| Release | foguete | altos e juntos | chama; em espera, suportes | decola e volta |
| Research Lead | lâmpada com antena | monóculo e um olho pequeno | rosca e pés | circula |

## Cenas
| Seção | O que o movimento conta | Entrada |
|---|---|---|
| Hero | O que não foi conferido se solta | ponteiro, toque, rolagem |
| Equipe | Quem faz o quê, e quem espera por quem | escolha de papel e estado; os olhos seguem o ponteiro |
| Missão | Oito passos, da frase ao branch; a câmera enquadra quem age e o commit `a41f09c`, recusado aqui, é o que o leitor arrasta no portão | rolagem; o fundo fica verde só no GO |
| Portão | Palavra não abre, teste abre | botões, ou arrastar o commit |
| Sandbox | O que está fora não entra | ponteiro empurra os caracteres; clique bate no vidro |
| Histórico | O que ninguém demonstrou: a equipe dorme | nenhuma |

**Ritmo.** Cenas cheias alternam com seções só de texto (Histórico, Instalar). Duas fronteiras de capítulo (equipe e portão) se dissolvem célula a célula. Títulos se revelam por linha, uma vez. Não há cursor próprio, tela de carregamento, som nem rolagem presa.

**Verdade.** As cenas trazem a palavra "Simulação". Os papéis foram descritos a partir do código do motor: numa missão, DevOps, QA e Security são checagens automáticas (`dte/release.py`, `judge`), e a revisão separada é dispensada em missões pequenas e de baixo risco (`dte/modes.py`, `review_waiver`).

**Sem movimento, sem JavaScript, sem WebGL.** O hero vira uma imagem da própria cena; os personagens saem em SVG do servidor; a missão é desenhada um passo por vez. O botão de pausa fica no hero e no rodapé.
