<p align="center"><img src="docs/assets/banner.png" alt="DEVTEAM ENGINE. Eight small characters work on a strand of loose code. A gate drops what fails, and one straight commit comes out." width="100%"></p>

<p align="center">
  <a href="https://xwiuu.github.io/devteam-engine/">Website</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="docs/guide/limitations.md">What is proven</a> ·
  <a href="README.pt-BR.md">Português</a>
</p>
<p align="center">
  <a href="https://github.com/Xwiuu/devteam-engine/actions/workflows/ci.yml"><img src="https://github.com/Xwiuu/devteam-engine/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI status"></a>
  <a href="https://github.com/Xwiuu/devteam-engine/releases"><img src="https://img.shields.io/github/v/release/Xwiuu/devteam-engine?include_prereleases&label=release&color=a9bfae&labelColor=0b0f0d" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/Xwiuu/devteam-engine?color=a9bfae&labelColor=0b0f0d" alt="Licence: Apache-2.0"></a>
</p>

**DEVTEAM ENGINE runs a team of coding agents in your own repository, on your machine.** You write one sentence. The team
specifies, plans, builds and reviews it. Then the controller, which is a program and not an agent, tests the exact commit
before any of it counts. You decide what gets merged.

> [!WARNING]
> **3.1.0rc3 is experimental.** It makes the Command Center guide you from the first screen, and was tested with simulated agents only: no real mission has run with it.
> In that mission Claude and Codex worked with real models, and the operator had to step in once. Autonomous delivery is not qualified.
> See [what is proven, simulated and pending](docs/guide/limitations.md).

![The Command Center: from an empty folder to a first mission, one question at a time; then a CTO, a Principal Engineer, four developers and the gates at work](docs/assets/demo.gif)

*The Command Center at twice its speed. First, the real program in an empty folder, with stand-ins for Claude and Herdr. Then `dte tui --demo`: that mission and its figures are simulated, as its screens say.*

## Quick start

**Just look.** On Linux x86-64 the demo needs no install, no account and no model:

```sh
curl -fLO https://github.com/Xwiuu/devteam-engine/releases/download/v3.1.0rc3/dte-3.1.0rc3.tar.gz
curl -fLO https://github.com/Xwiuu/devteam-engine/releases/download/v3.1.0rc3/dte-3.1.0rc3.tar.gz.sha256
sha256sum -c dte-3.1.0rc3.tar.gz.sha256 && tar xzf dte-3.1.0rc3.tar.gz
./dte-3.1.0rc3/bin/dte-tui --demo        # q quits
```

**Install it.** No root, no Python packages:

```sh
./dte-3.1.0rc3/install.sh                # copies into ~/.local
dte login                                 # opens the browser; the token stays in memory
dte doctor                                # says what is missing
```

You need Linux with user systemd, Python 3.11+, Git, [bubblewrap](https://github.com/containers/bubblewrap),
[Herdr](https://github.com/herdrdev/herdr) 0.9.x and Claude Code with a subscription.
The [installation guide](docs/guide/installation.md) covers each one, building from source and removal.

## Your first mission

Start with a new project, or with a repository you can afford to test, with everything committed. Python, Node, Go and Rust are
recognised; for anything else, [say how to test it](docs/guide/installation.md#your-repository). A project without tests is fine: the first task has to bring them.

```sh
mkdir my-app && cd my-app                 # or go to a repository you have
dte tui
```

The Command Center asks one question at a time: create or choose the project, its tests, trust, sign-in, the team (Economy, Balanced, Maximum quality or your own) and a spending limit.
Then it asks what to build, and shows the team, the limit and the risks before anything starts. `Ctrl+P` finds every command.
Write or paste what you want there, press `Ctrl+S` to look at what is about to start, and `Enter` starts it. If the CTO has a question, it appears there and you answer there.

<details><summary>The same with commands</summary>

```sh
cd my-repository
dte run "Reject unknown keys in the config file, with a clear error"
                                          # the first time it stops and asks for your trust
dte trust                                 # your decision: agents may work here
dte policy set api_max_usd 0.50           # a ceiling for the whole project, at list price
dte run "Reject unknown keys in the config file, with a clear error"
                                          # switches this checkout to the branch mission/M1
dte tui                                   # watch the team

dte progress                              # merge only after `[DONE]` and `CTO: GO`
git diff main...mission/M1                # read it, then merge it yourself
```
</details>

## How it works

```mermaid
flowchart TB
  you([You write one sentence]):::own --> plan[CTO specifies, Principal Engineer plans]:::model
  plan --> dev[Developers build, one worktree each]:::model
  dev --> check{{Controller runs the frozen criteria}}:::program
  check -- fails --> dev
  check -- passes --> review[A separate session reviews]:::model
  review -- asks for changes --> dev
  review -- accepts --> branch([Integrated into mission/M1]):::own
  branch --> gates{{DevOps, QA and Security checks}}:::program
  gates --> go[CTO decides]:::model
  go -- NO GO --> plan
  go -- GO --> merge([You read it and merge]):::own
  classDef own fill:#eef2ea,stroke:#0e1310,color:#0e1310
  classDef model fill:#a9bfae,stroke:#0e1310,color:#0e1310
  classDef program fill:#0e1310,stroke:#a9bfae,color:#eef2ea
```

*Green is a model. Black is a program, which runs commands and reads their result.*

Acceptance criteria are frozen before work starts, out of the agents' reach. A new commit starts with no results at all.
State lives in Git and a ledger, so a mission goes on after the controller is killed. More in [Architecture](docs/guide/architecture.md).

The engine picks the smallest team that fits, or you choose with `dte run --mode`:

| Mode | Developers | When it is picked |
|---|---|---|
| `solo` | 1 | one task that is neither complex, risky nor in a sensitive path; no separate review |
| `pair` | up to 2 | one task that does not fit `solo`, or several with at most two ready together |
| `elastic` | up to 6 | more than two independent tasks, if memory allows |
| `mission_critical` | up to 3 | critical risk: every delivery is reviewed |

## The crew

![The eight characters at work: CTO, Principal Engineer, Developer, DevOps, QA, Security, Release and Research Lead](docs/assets/crew.gif)

| Role | Job | Who does it |
|---|---|---|
| **CTO** | turns your sentence into a specification; decides last | model |
| **Principal Engineer** | plans the tasks; another session of the role reviews them | model |
| **Developer** | writes code in its own worktree and sandbox | model |
| **DevOps**, **QA** | run the project's checks and tests on the finished commit | program |
| **Security** | looks for known credential formats, plus any command you add | program |
| **Release** | prepares a local release candidate; publishing stays with you | program |
| **Research Lead** | plans research missions, which answer with checked evidence and no code | model |

## Isolation

Agents run in bubblewrap. Each sees the system, your tools and its own worktree, but not the rest of your home, the network or your
credential. Model calls leave through a local broker that adds the token. Push, merge and release are refused inside agent panes.

This is not a guarantee: your code is sent to the model provider, a kernel or bubblewrap flaw voids the isolation, and there has been
no external audit. The [security policy](SECURITY.md) lists what is and is not covered.

## Cost and limits

The broker stops Claude's model calls at your caps. **What other providers cost can be neither measured nor limited in US$**; the Command Center says so
beside each one. Defaults per project: 500 requests, 20 million tokens and **no dollar cap until you set one**.

```sh
dte policy set api_max_usd 0.50           # or "Spending limit" in the Command Center; estimated at list price, not what a subscription is charged
dte policy set api_model haiku            # only this family; then use `dte run --model haiku` (default: sonnet)
dte policy set memory_max_mib 4096        # per agent; there is a process limit too
```

The three ceilings (`api_max_*`) apply to a running team too, at its next pass. Other policies apply from the next `dte start`: if the controller is running, `dte stop` first. The same goes for `--model`.

## Your team, your providers

Each role can have its own provider, model and substitutes: screen 8 of the Command Center, or `dte team`. When a provider runs out of quota, fails or
loses its login, the next on your list goes on with the same branch and the same work. Without a team, Claude holds every role.

| Provider | Tested | Limits |
|---|---|---|
| **Claude Code** | real missions with earlier versions, a small one with 3.1.0rc1 | the caps above; your plan's limits are shown when it reports them |
| Codex | one small real task, in 3.1.0rc1; off until you choose it; the agent can read the login it works with | the same as the row below |
| Antigravity (`agy`), OpenCode, Kilo | **simulated only**; off until you choose them; the agent can read the login it works with | workers, memory and output tokens; the dollar cap covers Claude only |
| Kimi | **simulated only**; advice roles with you present, because its terms allow interactive use only | the same |
| Ollama | not available: it serves models and cannot work by itself | none |

[Providers and team](docs/guide/providers.md) explains sign-ins, substitution and what is not protected.

## The record so far

One run each. The 3.0 rows are the same Rust task with a small model (Haiku). Single runs do not show that the engine is better than anything.

| Version | Finished by itself | Hidden tests | What happened |
|---|---|---|---|
| 3.0.0rc6 | yes, 25 min | 113/113 | its final gate approved a small defect that it had noticed itself |
| 3.0.0rc8 | no | not run | the plan came in the wrong form twice; it stopped before any code |
| 3.0.0rc9 | no | 113/113 | the code was done; the final decision waited for ever at a permission question |
| 3.0.0rc10 | not run | not run | that question is now refused, shown with the real Claude Code and a fake model |
| 3.1.0rc1 | no | none existed | another, much smaller task in Python, with Claude (Opus, Sonnet) and Codex: approved after 7 min, for US$ 0.49 of Claude. The first final decision was cut by a cost cap, and the operator changed the model |
| **3.1.0rc3** | **not run** | not run | guided start; simulated agents only |
| 3.1.0rc2 | not run | not run | fixes what that mission found; simulated agents only |

Against Claude Code alone, on one task, rc6 cost 15% less at list price, took 2.7 times as long and showed no better quality.

## Roadmap

Features are frozen. What comes next is proof, in this order and without dates:

1. A real mission that finishes by itself with the current version, first with Claude and then with each other provider.
2. The same on other Linux distributions. [Reports are welcome](https://github.com/Xwiuu/devteam-engine/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22).
3. An integration suite that contributors can run.

## Contributing

Bug reports, platform reports and small fixes with a test are the most useful. Start with [CONTRIBUTING.md](CONTRIBUTING.md) and the
[open issues](https://github.com/Xwiuu/devteam-engine/issues). Something not working? [Troubleshooting](docs/guide/troubleshooting.md).
Report vulnerabilities [in private](SECURITY.md).

## Licence

[Apache License 2.0](LICENSE). Third-party notices are in [NOTICE](NOTICE).
