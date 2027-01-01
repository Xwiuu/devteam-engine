# Providers and team

Who works for each role is your choice: `dte tui`, screen 8, or `dte team`. Without a team, Claude Code holds every role, as before.

## What was tested

"Simulated" means: DTE was tested with a stand-in that speaks the documented output of that CLI, **not with the real service**. Checked on 2027-01-01.

| Provider | Tested | Works in missions | Login | Login visible to the agent |
|---|---|---|---|---|
| Claude Code | real (engine up to 3.0.0rc9); simulated for 3.1 | yes | `dte login` (subscription token of the official CLI) | no: it stays outside the sandbox |
| Codex | simulated; the real CLI was run without a model call | yes | your own `codex login` | yes, read-only; commands it runs are denied the file |
| Antigravity | simulated | yes | `dte provider login agy` | yes, read-only |
| OpenCode | simulated | yes | `dte provider login opencode` | yes, read-only |
| Kilo Code | simulated | yes | `dte provider login kilo` | yes, read-only |
| Kimi Code | simulated | only DevOps, QA, Security, Release, with a person present | `dte provider login kimi` | yes, read-only |
| Ollama | not available as an agent | no | none | none |

## Why some logins are not reused

- **Codex**: the sign-in file is used as it is, read-only, and never renewed from inside: a renewal there would end your own session.
  When it expires, open `codex` once. OpenAI advises against automating with a ChatGPT sign-in on public repositories.
- **Kilo Code**: its login is sealed with a key in the desktop keyring, which no agent may reach. DTE asks for a separate sign-in.
- **Antigravity, OpenCode, Kimi Code**: their homes also hold settings and other services' keys. DTE never copies your HOME; it asks for
  one sign-in of its own, by the official CLI, kept in `~/.local/state/dte/logins/`.
- **Kimi Code**: the vendor allows subscriptions for interactive use only, so no mission starts it on its own.
- **Ollama**: it serves models. It cannot edit files or run commands by itself.

## Team

    dte team preset multi-provider
    dte team set DEVELOPERS agy --fallback codex
    dte team set CTO claude:opus
    dte team keep my-team          # a preset for other projects

Roles: CTO, PRINCIPAL_ENGINEER, REVIEWER, DEVELOPERS, DEVOPS, QA, SECURITY, RELEASE, RESEARCH_LEAD. Up to three substitutes each, tried in order.
DevOps, QA, Security and Release can look and advise. **Their gates are always the checks the controller runs itself.**

## When a provider fails

A substitute takes over after: a quota or rate limit, an API error, an unavailable provider, a refused login, a session that keeps dying, or a
full context. The task keeps its branch, its worktree and its history; uncommitted work is saved first. The substitute starts only after every
process of the previous agent is gone.

A substitute whose login the agent can see never replaces, by itself, one whose login is hidden. You may accept that for a role
(`--accept-exposed-login`); the acceptance belongs to that project and is not carried by presets. `dte team clear` also withdraws the providers
that only the team had authorized.

## Network

Each provider reaches only its vendor's addresses, through a proxy outside the sandbox; the agent has no other network. Some providers of
OpenCode need one more: `dte provider enable opencode --hosts api.groq.com`.

An address that was refused shows as the event `egress-refused`. The lists come from each vendor's documentation and were not tried with the real
service: if one is missing, add it with `--hosts`. Every address you add is one more place the agent can send data to.

## What this does not protect

- Outside Claude, the agent can read the login it works with, and could send it to an address on its list.
- An agent writes its own session record. It can claim a limit that is not there and so cause a pause or a substitution. It cannot approve a delivery.
- `dte policy set agent_network on` removes the address list.

## Figures

Tokens, context, limits and cost appear when the CLI reports them, and `N/A` when it does not. Codex writes its limits in a file whose
format it does not promise to keep.
