<p align="center"><img src="docs/assets/banner.pt-BR.png" alt="DEVTEAM ENGINE. Oito pequenos personagens trabalham num fio de código solto. Um portão derruba o que falha, e sai um único commit, em linha reta." width="100%"></p>

<p align="center">
  <a href="https://xwiuu.github.io/devteam-engine/pt-br/">Site</a> ·
  <a href="#começo-rápido">Começo rápido</a> ·
  <a href="docs/README.md">Documentação (em inglês)</a> ·
  <a href="docs/guide/limitations.md">O que está provado</a> ·
  <a href="README.md">English</a>
</p>
<p align="center">
  <a href="https://github.com/Xwiuu/devteam-engine/actions/workflows/ci.yml"><img src="https://github.com/Xwiuu/devteam-engine/actions/workflows/ci.yml/badge.svg?branch=main" alt="Estado do CI"></a>
  <a href="https://github.com/Xwiuu/devteam-engine/releases"><img src="https://img.shields.io/github/v/release/Xwiuu/devteam-engine?include_prereleases&label=release&color=a9bfae&labelColor=0b0f0d" alt="Última release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/Xwiuu/devteam-engine?color=a9bfae&labelColor=0b0f0d" alt="Licença: Apache-2.0"></a>
</p>

**O DEVTEAM ENGINE põe uma equipe de agentes de código para trabalhar no seu repositório, na sua máquina.** Você escreve uma
frase. A equipe especifica, planeja, programa e revisa. Depois o controlador, que é um programa e não um agente, testa o commit
exato antes que qualquer coisa conte. Quem decide o merge é você.

> [!WARNING]
> **A 3.1.0rc4 é experimental.** Ela trabalha com as assinaturas que você já tem. Uma missão real pequena foi sozinha de uma pasta vazia a um resultado aprovado, com Claude e Codex;
> Antigravity e Kimi nunca foram testados com um modelo real. Uma missão pequena não qualifica a entrega autônoma.
> Veja [o que está provado, simulado e pendente](docs/guide/limitations.md) (em inglês).

![O Command Center: de uma pasta vazia à primeira missão, uma pergunta por vez; depois, CTO, Principal Engineer, quatro desenvolvedores e os portões em atividade](docs/assets/demo.gif)

*O Command Center no dobro da velocidade. Primeiro, o programa real numa pasta vazia, com substitutos do Claude, do Codex e do Herdr. Depois, `dte tui --demo`: essa missão e os números são simulados, como as telas informam.*

## Começo rápido

**Só para ver.** No Linux x86-64, a demonstração não pede instalação, conta nem modelo:

```sh
curl -fLO https://github.com/Xwiuu/devteam-engine/releases/download/v3.1.0rc4/dte-3.1.0rc4.tar.gz
curl -fLO https://github.com/Xwiuu/devteam-engine/releases/download/v3.1.0rc4/dte-3.1.0rc4.tar.gz.sha256
sha256sum -c dte-3.1.0rc4.tar.gz.sha256 && tar xzf dte-3.1.0rc4.tar.gz
./dte-3.1.0rc4/bin/dte-tui --demo        # q sai
```

**Para instalar.** Sem root e sem pacotes Python:

```sh
./dte-3.1.0rc4/install.sh                # copia para ~/.local
dte login                                 # abre o navegador, uma vez; o token fica fora do alcance dos agentes
dte doctor                                # diz o que falta
```

Você precisa de Linux com systemd de usuário, Python 3.11+, Git, [bubblewrap](https://github.com/containers/bubblewrap),
[Herdr](https://github.com/herdrdev/herdr) 0.9.x e Claude Code com assinatura.
O [guia de instalação](docs/guide/installation.md) (em inglês) explica cada um, a compilação e a remoção.

## A primeira missão

Comece com um projeto novo, ou com um repositório que você possa arriscar, com tudo commitado. A linguagem, ou as várias linguagens,
e os comandos de teste reais são [descobertos nos arquivos](docs/guide/quality.md) (em inglês). Numa pasta vazia, o CTO escolhe a partir do que você pedir. Um projeto sem testes serve: a primeira tarefa tem de trazê-los.

```sh
mkdir meu-app && cd meu-app               # ou entre num repositório que você já tem
dte tui
```

O Command Center só pergunta o que não consegue descobrir: onde está o projeto, se você confia nele e quem está na equipe. Ele mostra os agentes que este computador tem e propõe um para cada papel;
troque qualquer um e salve a equipe como padrão para os próximos projetos. Depois pergunta o que construir. `Ctrl+P` encontra todos os comandos.
Escreva ou cole ali o que você quer, tecle `Ctrl+S` para ver o que vai começar, e `Enter` inicia. Se o CTO tiver uma pergunta, ela aparece ali e você responde ali.

<details><summary>O mesmo com comandos</summary>

```sh
cd meu-repositorio
dte run "Rejeite chaves desconhecidas no arquivo de configuração, com um erro claro"
                                          # na primeira vez, para e pede a sua confiança
dte trust                                 # decisão sua: agentes podem trabalhar aqui
dte run "Rejeite chaves desconhecidas no arquivo de configuração, com um erro claro"
                                          # muda este checkout para o branch mission/M1
dte tui                                   # acompanhe a equipe

dte progress                              # só faça o merge depois de `[DONE]` e `CTO: GO`
git diff main...mission/M1                # leia e faça o merge você mesmo
```
</details>

## Como funciona

```mermaid
flowchart TB
  you([Você escreve uma frase]):::own --> plan[CTO especifica, Principal Engineer planeja]:::model
  plan --> dev[Developers programam, uma worktree cada]:::model
  dev --> check{{Controlador roda os critérios congelados}}:::program
  check -- falha --> dev
  check -- passa --> review[Outra sessão revisa]:::model
  review -- pede mudanças --> dev
  review -- aceita --> branch([Integrado em mission/M1]):::own
  branch --> gates{{Checagens de DevOps, QA e Security}}:::program
  gates --> go[CTO decide]:::model
  go -- NO GO --> plan
  go -- GO --> merge([Você lê e faz o merge]):::own
  classDef own fill:#eef2ea,stroke:#0e1310,color:#0e1310
  classDef model fill:#a9bfae,stroke:#0e1310,color:#0e1310
  classDef program fill:#0e1310,stroke:#a9bfae,color:#eef2ea
```

*Verde é um modelo. Preto é um programa, que roda comandos e lê o resultado.*

Os critérios de aceite são congelados antes do trabalho, fora do alcance dos agentes. Um commit novo começa sem nenhum resultado.
O estado fica no Git e num registro, então a missão continua mesmo que o controlador seja derrubado. Mais em [Arquitetura](docs/guide/architecture.md) (em inglês).

O motor escolhe a menor equipe que serve, ou você escolhe com `dte run --mode`:

| Modo | Desenvolvedores | Quando é escolhido |
|---|---|---|
| `solo` | 1 | uma tarefa sem complexidade alta, risco alto ou caminho sensível; sem revisão separada |
| `pair` | até 2 | uma tarefa que não cabe em `solo`, ou várias com no máximo duas prontas ao mesmo tempo |
| `elastic` | até 6 | mais de duas tarefas independentes, se a memória permitir |
| `mission_critical` | até 3 | risco crítico: toda entrega é revisada |

## A equipe

![Os oito personagens trabalhando: CTO, Principal Engineer, Developer, DevOps, QA, Security, Release e Research Lead](docs/assets/crew.gif)

| Papel | Trabalho | Quem faz |
|---|---|---|
| **CTO** | transforma a sua frase em especificação; decide por último | modelo |
| **Principal Engineer** | planeja as tarefas; outra sessão do mesmo papel revisa | modelo |
| **Developer** | escreve o código, em worktree e sandbox próprios | modelo |
| **DevOps**, **QA** | rodam as verificações e os testes do projeto no commit pronto | programa |
| **Security** | procura formatos conhecidos de credenciais, e roda o comando que você acrescentar | programa |
| **Release** | prepara uma versão candidata local; publicar continua com você | programa |
| **Research Lead** | planeja missões de pesquisa, que respondem com evidência conferida, sem código | modelo |

## Isolamento

Os agentes rodam no bubblewrap. Cada um vê o sistema, as suas ferramentas e a própria worktree, mas não o resto da sua home, a rede ou
a sua credencial. As chamadas ao modelo saem por um broker local, que adiciona o token. Push, merge e release são recusados nos painéis dos agentes.

Isto não é uma garantia: o seu código é enviado ao provedor do modelo, uma falha do kernel ou do bubblewrap anula o isolamento, e
não houve auditoria externa. A [política de segurança](SECURITY.md) (em inglês) lista o que está e o que não está coberto.

## As suas assinaturas, e nada mais

O DTE trabalha com os planos em que você já entrou. **Não pede chave de API, não compra nada e não tem preço para mostrar.** Um provedor que só funcionaria com chave de API
ou créditos pré-pagos é recusado, e a tela diz por quê.

A tela Usage mostra quanto de cada plano foi usado e quando ele renova, com tokens, contexto, memória e CPU. O que o provedor não informa aparece como `N/A`.
Nenhum trabalho novo começa com 95% de um limite usado, e as chamadas ao Claude param em 98%. Então o próximo provedor que você autorizou assume, ou o trabalho fica guardado e continua sozinho quando o plano renova.

**Uma coisa só você pode garantir:** se o "extra usage" estiver ligado na sua conta Claude, desligue lá. O DTE para antes do limite e ao primeiro sinal de uso extra, mas quem decide o que é cobrado é a conta.

```sh
dte provider list                         # quem está pronto, quem precisa de login, quem não pode ser usado e por quê
dte policy set api_model haiku            # só esta família do Claude; depois use `dte run --model haiku` (padrão: sonnet)
dte policy set memory_max_mib 4096        # por agente; também há limite de processos
```

Por padrão, um projeto também para em 500 chamadas e 20 milhões de tokens do Claude. Esses dois valem para a equipe em andamento, na próxima volta do controlador; as outras políticas, e `--model`, a partir do próximo `dte start`.

## Sua equipe, seus provedores

Cada papel tem provedor, modelo e substituto próprios: a tela Team, ou `dte team`. Quando um provedor chega ao limite, falha ou
perde o login, o próximo da sua lista continua no mesmo branch e com o mesmo trabalho.

| Provedor | Testado | No modo padrão |
|---|---|---|
| **Claude Code** | missões reais, a última com a 3.1.0rc4 | um plano Claude, por `dte login` |
| **Codex** | real, como desenvolvedor e revisor, com a 3.1.0rc4 | um plano ChatGPT, pelo login que você já tem; o agente consegue lê-lo. Recusado quando a conta tem créditos |
| Antigravity (`agy`) | detectado e recusado de verdade; **trabalho só simulado** | precisa de um login para o DTE; os créditos pagos ficam desligados |
| Kimi Code | detectado de verdade; **trabalho só simulado** | só DevOps, QA, Security e Release, com você presente: os termos só permitem uso interativo |
| OpenCode, Kilo | detectados de verdade; trabalho simulado | recusados: usam chaves de API ou créditos pré-pagos |
| Ollama | indisponível | serve modelos e não trabalha sozinho |

[Provedores e equipe](docs/guide/providers.md) (em inglês) explica logins, substituição e o que não está protegido.

## O histórico até aqui

Uma execução por versão. As linhas da 3.0 são a mesma tarefa em Rust, com um modelo pequeno (Haiku). Execuções únicas não mostram que o motor seja melhor do que qualquer alternativa.

| Versão | Terminou sozinha | Testes ocultos | O que aconteceu |
|---|---|---|---|
| 3.0.0rc6 | sim, 25 min | 113/113 | o portão final aprovou um pequeno defeito que ele mesmo tinha notado |
| 3.0.0rc8 | não | não rodaram | o plano veio no formato errado duas vezes; parou antes de qualquer código |
| 3.0.0rc9 | não | 113/113 | o código estava pronto; a decisão final ficou esperando para sempre numa pergunta de permissão |
| 3.0.0rc10 | não rodou | não rodaram | essa pergunta agora é recusada, como mostrado com o Claude Code real e um modelo falso |
| 3.1.0rc1 | não | não havia | outra tarefa, bem menor, em Python, com Claude (Opus, Sonnet) e Codex: aprovada em 7 min, com US$ 0,49 de Claude. A primeira decisão final foi cortada por um teto de custo, e o operador trocou o modelo |
| **3.1.0rc4** | **sim, 5 min** | não havia | de uma pasta vazia, um comando pequeno em Python, por Claude (Opus decide, Sonnet planeja) e Codex. A primeira decisão final foi NO GO por um defeito verdadeiro; ele foi corrigido e aprovado sem ninguém intervir |
| 3.1.0rc3 | não rodou | não rodaram | início guiado; só agentes simulados |
| 3.1.0rc2 | não rodou | não rodaram | corrige o que aquela missão revelou; só agentes simulados |

Contra o Claude Code sozinho, numa única tarefa, a rc6 custou 15% menos a preço de tabela, levou 2,7 vezes mais tempo e não mostrou qualidade melhor.

## Próximos passos

As funcionalidades estão congeladas. O que vem agora é prova, nesta ordem e sem datas:

1. Missões reais maiores que terminem sozinhas, e a primeira com o Antigravity.
2. O mesmo em outras distribuições Linux. [Relatos são bem-vindos](https://github.com/Xwiuu/devteam-engine/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22).
3. Uma suíte de integração que quem contribui consiga rodar.

## Como contribuir

O que mais ajuda são relatos de defeitos, relatos de plataforma e correções pequenas com teste. Comece pelo [CONTRIBUTING.md](CONTRIBUTING.md) (em inglês) e pelas
[issues abertas](https://github.com/Xwiuu/devteam-engine/issues); pode escrever em português. Algo não funciona? [Solução de problemas](docs/guide/troubleshooting.md) (em inglês).
Relate vulnerabilidades [em privado](SECURITY.md).

## Licença

[Apache License 2.0](LICENSE). Os avisos de terceiros estão em [NOTICE](NOTICE).
