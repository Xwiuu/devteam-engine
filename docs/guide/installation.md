# Installation

## Requirements
| Needed | Why | Check |
|---|---|---|
| Linux with user systemd | memory and process limits of each agent | `systemctl --user show-environment` |
| Python 3.11+ at `/usr/bin/python3` | the controller; standard library only | `/usr/bin/python3 --version` |
| Git | worktrees, and the record of what was delivered | `git --version` |
| [bubblewrap](https://github.com/containers/bubblewrap) | the sandbox | `bwrap --version` |
| [Herdr](https://github.com/herdrdev/herdr) 0.9.x | the agents' terminals | `herdr --version` |
| [Claude Code](https://code.claude.com/docs) with a subscription | the agents | `claude --version` |

The Command Center in the release is one static x86-64 binary. On another architecture, build it from source.
Missions have run on one Fedora host only. If you try another distribution, a [report](https://github.com/Xwiuu/devteam-engine/issues) helps, whether it works or not.

**Ubuntu** may forbid the unprivileged user namespaces that bubblewrap is made of. The project's CI turns that rule off with
`sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`. It is a protection of the whole system, so decide for yourself whether to do the same on your machine.

## From the release
```sh
curl -fLO https://github.com/Xwiuu/devteam-engine/releases/download/v3.0.0rc10/dte-3.0.0rc10.tar.gz
curl -fLO https://github.com/Xwiuu/devteam-engine/releases/download/v3.0.0rc10/dte-3.0.0rc10.tar.gz.sha256
sha256sum -c dte-3.0.0rc10.tar.gz.sha256
tar xzf dte-3.0.0rc10.tar.gz
./dte-3.0.0rc10/install.sh
dte login
dte doctor
```
The installer needs no root and no network. It writes `~/.local/share/dte` and `~/.local/bin/dte`, and says so if `~/.local/bin` is not on your `PATH`.
`dte login` runs Claude Code's own `setup-token`. The token is kept in memory, outside the sandbox, so you sign in again after a reboot.

## From source
```sh
git clone https://github.com/Xwiuu/devteam-engine && cd devteam-engine
(cd rust && cargo build --release)          # Rust 1.88+; without it there is no `dte tui`
./install.sh
```

## Your repository
The controller has to know how to test your project. Two kinds are recognised:

| Found | Tests | Notes |
|---|---|---|
| `Cargo.toml` | `cargo test --offline` | dependencies already downloaded; a new test only counts as such in `tests/*.rs` |
| `pyproject.toml`, `setup.py` or any `.py` | `python3 -m pytest` | `pytest` and your dependencies must be visible to the sandbox |

For anything else, `dte run` stops with `no quality profile fits this repository`. Write a small file outside the repository and load it once:
```json
{"name": "make", "test": "make test", "tests": ["tests/*"], "checks": [{"id": "build", "run": "make"}]}
```
```sh
dte profile set ~/make.json
```
`test` runs on every commit, `tests` says which files are tests, and each of the `checks` has to exit with 0. Agents and checks have no network, so whatever they need must already be installed.

## Beside another version
```sh
./install.sh --prefix ~/dte3                # then ~/dte3/bin/dte
```
Never run two versions on the same project at once.

## Upgrade and remove
Stop your projects with `dte stop`, then run the new `install.sh`. To remove, run `./install.sh --uninstall`: the projects' records stay in `~/.local/state/dte`
until you delete them.

Next: [your first mission](../../README.md#your-first-mission) · [troubleshooting](troubleshooting.md)
