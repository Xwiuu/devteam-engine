# Security

## Reporting
Report vulnerabilities privately through GitHub's "Report a vulnerability" on this repository, not in a public issue. Include the
version (`dte --version`) and the smallest steps that show it. There is no bounty and no guaranteed response time.

Only the latest release candidate is supported. **Do not use 1.0.0rc1**: it has three known isolation flaws, fixed in 2.0.

## What is protected
| Asset | How |
|---|---|
| Your files | an agent sees the system, the tools and its own worktree, not the rest of your home |
| Your Claude credential | never enters the sandbox; a local broker adds it, for model inference only, to one host only |
| Logins of other providers | only the one of the provider at work is mounted, read-only, and only for its own agent, which **can read it** |
| Network | checks have none; agents reach the model provider only: Claude through the broker, others through a proxy with a list of addresses |
| Your repository | each worker has a private copy of `.git`; only its task branch is brought in, after checks |
| Acceptance criteria | frozen out of the agents' reach |
| Publication | push, pull request, merge and release are your commands, refused inside agent panes |
| The project you only look at | nothing of it runs before you trust it, and never outside the sandbox |
| Your terminal | text written by agents loses control characters before the Command Center or `dte memory` prints it |
| Consumption | only subscriptions by default: API keys and credits are refused; caps on calls, tokens and model; memory and process limits per agent |

The Command Center opens the project's files without following links inside agents' folders or blocking on pipes, limits what
it reads from them, and acts only by running `dte`, with the commands you could type. It also starts Herdr.

## What is not
- Your repository is sent to the model provider, on your account.
- Agents share a terminal with their pane. Keep `sysctl dev.tty.legacy_tiocsti` at 0, the default of most distributions; at 1 a program could type into it.
- An agent of a provider other than Claude can read the login it works with, and could send it to an address on that provider's list. These providers are off until you choose them.
- What an agent writes in its terminal reaches the Herdr pane as it is, escape sequences included.
- A kernel or bubblewrap flaw voids the isolation. CPU and disk are not limited.
- `~/.local/bin`, `~/.local/lib`, `~/.nvm`, `~/.cargo/bin` and `/etc` are readable by agents: keep no secret there. So are the packages already downloaded for the tools the project uses (`~/.m2/repository`, `~/.cargo/registry`, `~/go/pkg/mod`, `~/.gradle/caches`, `~/.pub-cache`), which may hold private ones.
- CTO, engineer, developers and reviewer are models of one family, unless you choose otherwise: their review is not an independent audit.
- The default SECURITY gate only looks for known credential formats in added lines. Add your own: `dte release check SECURITY "<command>"`.
- A test report is written next to the code under test and could be forged by it; `check` criteria are not affected.
- Context percentages and session figures come from files the agent can write. For Claude they are for display. For the other providers they also say why a session failed, so an agent can cause a pause or a substitution, but not an approval.
- DTE cannot switch off extra usage in your Claude account: do it there. With `subscription_only off`, what other providers cost is neither measured nor limited.
- `subscription_only off`, `--unguarded`, `--accept-exposed-login`, `--hosts`, `--isolation write` and `agent_network on` remove protections.

**If you suspect a leak:** `rm -f ~/.local/state/dte/logins/claude/token "$XDG_RUNTIME_DIR/dte/claude.token"` cuts access at once; then revoke the token in your account.
