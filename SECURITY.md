# Security

## Reporting
Report vulnerabilities privately through GitHub's "Report a vulnerability" on this repository, not in a public issue. Include the
version (`dte --version`) and the smallest steps that show it. There is no bounty and no guaranteed response time.

Only the latest release candidate is supported. **Do not use 1.0.0rc1**: it has three known isolation flaws, fixed in 2.0.

## What is protected
| Asset | How |
|---|---|
| Your files | an agent sees the system, the tools and its own worktree, not the rest of your home |
| Your credential | never enters the sandbox; a local broker adds it, for model inference only, to one host only |
| Network | agents and checks have none; the broker is the only way out |
| Your repository | each worker has a private copy of `.git`; only its task branch is brought in, after checks |
| Acceptance criteria | frozen out of the agents' reach |
| Publication | push, pull request, merge and release are your commands, refused inside agent panes |
| Your terminal | text written by agents loses control characters before the Command Center or `dte memory` prints it |
| Consumption | caps on calls, tokens, dollars and model; memory and process limits per agent |

The Command Center opens the project's files without following links inside agents' folders or blocking on pipes, limits what
it reads from them, writes nothing, and starts only Herdr.

## What is not
- Your repository is sent to the model provider, on your account.
- Agents share a terminal with their pane. Keep `sysctl dev.tty.legacy_tiocsti` at 0, the default of most distributions; at 1 a program could type into it.
- A kernel or bubblewrap flaw voids the isolation. CPU and disk are not limited.
- `~/.local/bin`, `~/.local/lib`, `~/.nvm`, `~/.cargo/bin` and `/etc` are readable by agents: keep no secret there.
- CTO, engineer, developers and reviewer are models of one family: their review is not an independent audit.
- The default SECURITY gate only looks for known credential formats in added lines. Add your own: `dte release check SECURITY "<command>"`.
- A test report is written next to the code under test and could be forged by it; `check` criteria are not affected.
- Context percentages and session figures come from files the agent can write. They are for display; no decision uses them.
- `--unguarded`, `--isolation write` and `agent_network on` remove protections.

**If you suspect a leak:** `rm "$XDG_RUNTIME_DIR/dte/claude.token"` cuts access at once; then revoke the token in your account.
