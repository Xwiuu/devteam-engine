# Providers and team

Who works for each role is your choice: the Team screen of `dte tui`, or `dte team`. The screen proposes a team from what this computer has, and never puts Claude in every role without saying so.

## Subscriptions only

By default DTE uses only the plans you are signed in to: no API key, no credits, no extra usage. What cannot be assured is refused, and the screen says why.

| Provider | How its plan is recognised | What is refused |
|---|---|---|
| Claude Code | the token of its own `claude setup-token` | API keys; fast mode, Fable and the one-million context of 4.6 models, which are billed apart; every call from 98% of a limit, or after any sign of extra usage, until the renewal |
| Codex | its own `codex app-server`, asked without running a model and without renewing your login | API keys; an account with credits, because Codex spends them by itself at the limit; new work from 95% of a limit |
| Antigravity | `agy usage`; its paid credits are switched off for every session | new work from 95% of a limit |
| Kimi Code | its settings | anything with nobody present: its guidelines allow subscriptions for interactive use only |
| OpenCode, Kilo Code | | everything: they work with API keys or prepaid credits |

**Extra usage of Claude** can only be ruled out in your account: turn it off there. DTE stops before, and at the first sign of it, but one call may already have been answered.
If you upgrade your plan while Claude is stopped at a limit, run `dte login --force`: the new sign-in starts without what the old plan said.

`dte policy set subscription_only off` lifts this on purpose, for one project. OpenCode and Kilo can then be used, `dte policy set api_max_usd` sets a ceiling for Claude at list price, and **what other providers cost is neither measured nor limited**.

## At a limit

The next provider on your list takes over, with the same branch and the same work. With none, the agent is stopped, its files stay, and it goes on by itself when the plan renews, or earlier if a substitute becomes available.
A plan that does not say when it renews waits for `dte provider reset NAME`.

## States

| State | Meaning |
|---|---|
| Ready | installed, signed in on a plan, with room left |
| Login required | `dte login`, `codex login`, or one sign-in for DTE (`dte provider login agy`) |
| Restricted | it may work only with you present (Kimi) |
| Unavailable | it cannot be used on a plan now; the reason is beside it |
| Not installed | |

## What was tested

"Simulated" means: DTE was tested with a stand-in that speaks the documented output of that CLI, **not with the real service**. Checked on 2027-01-02.

| Provider | Detection, on a real computer | Work | Login visible to the agent |
|---|---|---|---|
| Claude Code | yes | real, with 3.1.0rc4 | no: it stays outside the sandbox |
| Codex | yes | real as developer and reviewer, with 3.1.0rc4; other roles simulated | yes, read-only; commands it runs are denied the file |
| Antigravity | yes, up to "Login required" | simulated | yes, read-only |
| Kimi Code | yes, up to "Login required" | simulated; only DevOps, QA, Security, Release | yes, read-only |
| OpenCode, Kilo Code | yes: refused | simulated | yes, read-only |
| Ollama | not available as an agent | none | none |

## Why some logins are not reused

- **Codex**: the sign-in file is used as it is, read-only, and never renewed from inside: a renewal there would end your own session.
  When it expires, open `codex` once. OpenAI advises against automating with a ChatGPT sign-in on public repositories.
- **Kilo Code**: its login is sealed with a key in the desktop keyring, which no agent may reach. DTE asks for a separate sign-in.
- **Antigravity, OpenCode, Kimi Code**: their homes also hold settings and other services' keys. DTE never copies your HOME; it asks for
  one sign-in of its own, by the official CLI, kept in `~/.local/state/dte/logins/`.
- **Kimi Code**: the vendor allows subscriptions for interactive use only, so no mission starts it on its own.
- **Ollama**: it serves models. It cannot edit files or run commands by itself.

## Team

    dte team set CTO claude:opus
    dte team set DEVELOPERS agy --fallback codex
    dte team default save          # every new project begins with this team; `clear` forgets it
    dte team keep my-team          # a preset to choose by name

Roles: CTO, PRINCIPAL_ENGINEER, REVIEWER, DEVELOPERS, DEVOPS, QA, SECURITY, RELEASE, RESEARCH_LEAD. Up to three substitutes each, tried in order.
DevOps, QA, Security and Release can look and advise. **Their gates are always the checks the controller runs itself.**

## When a provider fails

A substitute takes over after: a quota or rate limit, an API error, an unavailable provider, a refused login, a session that keeps dying, or a
full context. The task keeps its branch, its worktree and its history; uncommitted work is saved first. The substitute starts only after every
process of the previous agent is gone.

A substitute whose login the agent can see never replaces, by itself, one whose login is hidden. You may accept that for a role
(`--accept-exposed-login`); the acceptance belongs to that project and is not carried by presets, only by the default team, which says so when you save it.
A default team does not come over a provider you disabled in a project, nor over `dte team clear`. `dte team clear` also withdraws the providers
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

Tokens, context and limits appear when the CLI reports them, and `N/A` when it does not. Codex writes its limits in a file whose
format it does not promise to keep.
