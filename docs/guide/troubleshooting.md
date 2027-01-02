# Troubleshooting

Start with `dte doctor`. It changes nothing and calls no provider. Inside a repository it checks the project too.

## Setting up
| Message | What to do |
|---|---|
| `herdr not found`, `claude not found` | install it and make sure it is on `PATH` |
| `herdr version` fails | only Herdr 0.9.x is supported |
| `bubblewrap cannot confine workers` | install bubblewrap; on Ubuntu, see [user namespaces](installation.md#requirements) |
| `no user systemd scopes for memory/process limits` | log in to a normal session with user systemd; in containers and some remote shells there is none |
| `model credential: ... dte login` | sign in; the token does not survive a logout or a reboot |
| `Herdr's Claude integration is installed` | `herdr integration uninstall claude`: it would resume sessions behind the controller's back |
| `without the Command Center` | [build it from source](installation.md#from-source) and install again |

## During a mission
| What you see | What to do |
|---|---|
| The first `dte run` stops and asks for trust | read the repository, then `dte trust` and run it again |
| `... is or contains your HOME: it is never a DTE project` | your home directory is a Git repository, and this folder has none of its own. In the folder, `dte new .` (or Setup, "Create one here"). The repository of your home is not touched. Its worktrees and submodules are refused too. In a container, this also happens when the user's home is the project folder: give the user another home |
| `dte start` says roles are `not open yet` | the controller works and goes on trying; the message and `dte status` say why |
| `no quality profile fits this repository` | [say how to test it](installation.md#your-repository) |
| `dte run` refuses to begin | commit or ignore everything, untracked files included; the mission starts from a commit |
| Calls are refused after `api_model` was set | the model in use has to match it: `dte stop`, then `dte start --model haiku` |
| The mission is `BLOCKED` | `dte progress` gives the cause; fix it, then `dte retry` |
| It asks you something | `dte answer "..."` |
| A provider is down | `dte status` says why and for how long; after fixing it, `dte provider reset claude` |
| A substitute does not take over | its login is visible to the agent and the first one's is not: accept it for that role, or choose another. [Why](providers.md#when-a-provider-fails) |
| Event `egress-refused` | the provider asked for an address that is not on its list: `dte provider enable NAME --hosts ADDRESS`, if you know what it is |
| `this project seems to have tests` | the recognised command does not run them: give the one that does, in Setup |
| A cap of this project was reached | raise it on purpose, for example `dte policy set api_max_requests 1000`; then `dte provider reset claude` |
| A plan is at its limit | nothing: a substitute takes over, or the work goes on by itself at the renewal shown in Usage. To go on now, add a substitute in the Team screen. After an upgrade of the Claude plan: `dte login --force` |
| A provider is Unavailable | the reason is beside it: an API key instead of a plan, credits in the account, or a full limit |
| The machine or the controller died | after a reboot, `dte login` first; then `dte start` continues from the record. If you started without the token: `dte login`, then `dte provider reset claude` |
| Nothing moves for a long time | the project's own tests run for every commit; `dte status` shows what each task waits for |

## Command Center
- **A key does nothing right after resizing the window.** Press another one. It is a known defect of the terminal library.
- **`dte-tui` keeps a core busy after its terminal is gone.** It can happen when the terminal disappears without closing the session. `pkill -u "$USER" -x dte-tui` ends every
  Command Center you have open; the missions are not affected.
- **Broken characters.** Try `dte tui --ascii`.

## Still stuck?
See [Support](../../SUPPORT.md). Before posting a log, read it: it may name your files, and agents may have quoted your code.
