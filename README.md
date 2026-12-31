# DEVTEAM ENGINE

A team of coding agents that works in **your** repository, on your machine. You describe the mission; a CTO specifies it, a
Principal Engineer plans it, up to six developers implement in parallel (one Git worktree each), a separate session reviews,
the controller verifies the integrated commit, and the CTO decides. Nothing is published without you.

![The Command Center running its built-in simulation](docs/assets/demo.gif)

*The recording shows `dte tui --demo`: a simulated mission, marked as such on every screen.*

**Status: `3.0.0rc10`, experimental release candidate. Autonomous delivery is not qualified: no real mission has finished with this version.** Read [what has and has not been proven](docs/guide/limitations.md) before relying on it.

## What makes it different
- **Evidence, not claims.** Acceptance criteria are frozen before work starts. The controller runs them itself on the exact commit
  it integrates. An agent saying "done" proves nothing.
- **A real sandbox.** Every agent runs in [bubblewrap](https://github.com/containers/bubblewrap) without network, without your
  home directory and without your credential. Model calls go through a local broker that adds the token and enforces your limits.
- **The smallest team that fits.** One worker for a small change, up to six when tasks are independent and memory allows.
- **You can watch it.** The Command Center shows who is doing what, on which model, with how much context, and what it cost.
  Press `a` to open any agent's real terminal.
- **It survives interruptions.** Kill the controller, the terminal server or the machine: work resumes from Git and the ledger.

## Requirements
Linux with user systemd · Python 3.11+ at `/usr/bin/python3` · Git · bubblewrap · [Herdr](https://github.com/herdrdev/herdr) 0.9.x ·
Claude Code with a subscription. No Python dependencies. The Command Center is one static binary (x86-64); elsewhere, build it with Rust 1.88+.

## Install
```sh
./install.sh                    # copies into ~/.local; no root, no network
dte login                       # opens the browser; the token is kept in memory only
dte doctor                      # says what is missing
```
From a source checkout, build the Command Center first: `cd rust && cargo build --release`.
Side by side with another version: `./install.sh --prefix ~/dte3`. Remove: `./install.sh --uninstall` (project state is kept).

## First mission
```sh
cd my-repository                      # everything committed, tests passing
dte run "what you want"               # the first time it only initialises and asks for trust
dte trust                             # your decision: agents may work in this repository
dte policy set api_model haiku        # optional: only this family of models
dte policy set api_max_usd 0.50       # optional: a cost ceiling, at list price
dte run "what you want" --model haiku
dte tui                               # watch the team
```
The result is on branch `mission/M1`. Review it and merge when you want.

## Measured so far
One run each, on the same Rust task, with a small model (Haiku). These are records of single runs, not a claim to be better than anything.

| Version | Finished by itself | Hidden tests | What happened |
|---|---|---|---|
| 3.0.0rc6 | yes, 25 min | 113/113 | its final gate approved a small defect that it had noticed itself |
| 3.0.0rc8 | no | - | the plan came in the wrong form twice; stopped before any code |
| 3.0.0rc9 | no | 113/113 | the code was done; the final decision waited for ever at a permission question |
| 3.0.0rc10 | not run | - | that question can no longer appear; shown with the real Claude Code and a fake model |

Against Claude Code alone on one task, rc6 was 15% cheaper at list price, took 2.7 times as long, and showed no better quality.

## Documentation
| | |
|---|---|
| [Command Center](docs/guide/command-center.md) | screens, keys, where each figure comes from |
| [Adaptive engineering](docs/guide/adaptive.md) | model ladder, project memory, plan simulation, record audit |
| [Architecture](docs/guide/architecture.md) | the parts, who may write what, the Rust migration |
| [Limitations](docs/guide/limitations.md) | proven, simulated and pending |
| [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changes](CHANGELOG.md) | |

## Licence
[Apache License 2.0](LICENSE). Third-party notices: [NOTICE](NOTICE).
