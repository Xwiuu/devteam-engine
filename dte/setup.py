"""Where a folder stands on its way to a first mission, as data: each step with its state and the one command that settles it. `dte tui`
shows it and runs those commands; it decides nothing itself. Looking changes nothing and calls no provider."""
import contextlib, json, os, shutil, subprocess, time
from pathlib import Path

from . import bootstrap, broker, guard, mission, policy, prices, profiles, providers, sandbox, team
from .project import Project, ProjectError, base as state_base, holds_home
from .sandbox import TOOLS
from .store import Store, read_regular

DONE, TODO, WAIT = "done", "todo", "wait"          # wait: an earlier step comes first
SIGN_IN = {"agy": ["agy", "login", "--no-browser"], "kimi": ["kimi", "login", "--region", "global"],
           "opencode": ["opencode", "auth", "login"], "kilo": ["kilo", "auth", "login"]}


# what each step asks, and why, for somebody who never read the documentation
ASKS = {
    "tools": ("Your computer needs a little preparation", "Your team runs on a few programs. Install what is missing in another terminal, then come back and check again."),
    "repository": ("Let's create your project here", "Everything your team makes is kept in Git, so that any change can be looked at and undone. This creates the repository."),
    "commit": ("Let's save a starting point", "All work is compared with a first commit. Yours will hold the files that are here now."),
    "project": ("This folder needs your attention", ""),
    "trust": ("Do you trust this folder?", "Agents will run its code, inside a sandbox that hides your other files. Say yes only to code you wrote or looked at."),
    "tests": ("Let's configure how your project is tested", "No work is accepted until your tests pass. They are run by DTE itself, not by the agents."),
    "login": ("Connect your Claude account", "Claude's own sign-in opens in your browser. The token is kept outside the sandbox, where no agent can read it."),
}
INSTALL = {"git": "git: your system's package manager has it", "herdr": "herdr, the agents' terminals: https://github.com/herdrdev/herdr",
           "claude": "claude, Claude Code: https://code.claude.com/docs"}


class Refused(ValueError): pass


def step(key, title, state, detail, *actions):
    """An action: {"label", "args": of `dte`, "terminal": it needs the screen, "ask": what the person types is added at the end, "flag" and
    "then": a second question, and the option its answer goes into, "warn": what has to be agreed to first}."""
    ask, why = ASKS.get(key, ("", ""))
    return {"id": key, "title": title, "state": state, "detail": detail, "asks": ask, "why": why, "actions": list(actions) if state == TODO else []}


def act(label, *args, terminal=False, ask="", warn="", flag="", then=""):
    return {"label": label, "args": list(args), "terminal": terminal, "ask": ask, "warn": warn, "flag": flag, "then": then}


def unprepared(rules):
    """What this computer lacks to run a team: the same things `dte start` refuses for, each with what to do."""
    claude = os.environ.get("DTE_CLAUDE_BIN", "claude")
    out = [f"install {INSTALL.get(t, t)}" for t in ("git", "herdr", claude) if not shutil.which(t)]
    if not guard.available():
        out.append("bubblewrap cannot confine agents here: install it (package `bubblewrap`), or allow unprivileged user namespaces")
    if (rules["memory_max_mib"] or rules["tasks_max"]) and not sandbox.limits_available():
        out.append("systemd cannot limit the memory of agents here: sign in to a normal user session, where `systemctl --user` works")
    hooks = Path.home() / ".claude/settings.json"
    if hooks.exists() and "herdr-agent-state" in hooks.read_text(errors="replace"):
        out.append("Herdr's Claude integration resumes sessions on its own: uninstall it in Herdr's settings")
    return out


def steps(where):
    found, out = bootstrap.look(where), []
    known = {"memory_max_mib": 0, "tasks_max": 0}                          # without a project, nobody set or lifted a limit yet
    with contextlib.suppress(ProjectError):
        known = policy.load(Project.open(where).state)
    lacks = unprepared(known)
    out.append(step("tools", "Programs", TODO if lacks else DONE, "; ".join(lacks) or "git, herdr, claude and bubblewrap"))
    root, outer = found["root"], found.get("outer")
    if holds_home(root) or ".git" in Path(root).parts or outer and (Path(root) / ".git").exists():
        said, offer = f"{root} is part of your HOME's repository, or is or contains HOME, and is never a project: open or create another folder", []
        with contextlib.suppress(ProjectError):                        # registered by an earlier version
            old = Project.open(root, ending=True)
            said = f"{old.repo} holds your HOME and was registered by an earlier version: stop its team, take the trust back, and use another folder"
            offer = [act("Stop its team", "stop", warn="every agent ends now; tasks, branches and worktrees are kept")] + ([act("Take the trust back", "trust", "--revoke")] if policy.load(old.state)["trusted"] else [])
    else:
        said = root if found["repository"] else f"{root} is not a Git repository" + (f" of its own ({outer} holds your HOME and is not used)" if outer else "")
        offer = [act("Create the project here", "new", root, warn=f"{root} becomes a repository of its own; {outer} is not touched" if outer else "")]
    out.append(step("repository", "Git repository", DONE if found["repository"] else TODO, said, *offer))
    if not found["repository"] and not any(a["args"][0] == "new" for a in offer):      # no project can be here: another folder is the way
        out[-1].update(elsewhere=True, asks="Let's choose a folder for your project", why="A project lives in a folder of its own, never in your home folder.")
    loose, n = found["loose"], len(found["loose"])
    if found["commits"]:
        first = (DONE, "the project has a history", [])
    elif not found["repository"]:
        first = (WAIT, "after the repository", [])
    elif not loose:
        first = (TODO, "nothing was ever committed: DTE compares all work with a first commit", [act("Make an empty first commit", "setup", "commit")])
    else:
        first = (TODO, f"{n} file(s) here were never committed: {', '.join(loose[:5])}{' ...' if n > 5 else ''}",
                 [act(f"Commit these {n} file(s)", "setup", "commit", "--include-files", warn=f"commits {n} file(s) in your name")])
    out.append(step("commit", "First commit", first[0], first[1], *first[2]))
    p = None
    if found["commits"]:
        try:
            p = Project.open(found["root"])
        except ProjectError as e:
            if "run `dte init`" not in str(e):
                out.append(step("project", "Project", TODO, str(e)))
                return None, out
    rules = policy.load(p.state) if p else policy.DEFAULTS
    out.append(step("trust", "Trust", DONE if rules["trusted"] else TODO if found["commits"] else WAIT,
                    f"agents may run the code of {root}, confined" if rules["trusted"] else
                    f"agents will run the code of {root}, inside the sandbox: only you can allow that" if found["repository"] else "after the repository",
                    act("Trust this repository", "setup", "trust", warn=f"{root} (agents will run the code in this folder, confined)")))
    profile = profiles.load(p.state) if p else None
    guessed = bootstrap.language(found["root"]) if found["commits"] else ""
    empty = found["commits"] and not profile and not guessed
    if profile:
        files = subprocess.run(["git", "-C", found["root"], "-c", "core.fsmonitor=false", "ls-files"], capture_output=True, text=True).stdout.split("\n")
        said = f"{profile['name']}: {profile['test']}"
        if profiles.untested(profile, files):
            package = (read_regular(Path(found["root"]) / "package.json") or b"").decode(errors="replace")
            if other := profiles.unclaimed(profile, files, package):
                said, profile = f"{other}, which {profile['name']} does not run: choose Another command", None
            else:
                said += "  (no tests yet: the first task of the first mission has to bring them)"
    else:
        said = f"this looks like {guessed}" if guessed else "nothing here says which language: choose one" if empty else "after the first commit"
    offers = [act(f"Use {guessed}", "profile", "set", guessed)] if guessed else []
    offers += [act(f"{name}", "profile", "set", name) for name in ("python", "node", "go", "rust") if name != guessed]
    offers.append(act("Another command ...", "setup", "tests", ask="The command that runs your tests. It has to write a JUnit XML report to \"$DTE_REPORT\"",
                      flag="--tests", then="Which files are tests? As globs, such as tests/* or spec/*.rb"))
    out.append(step("tests", "Tests", DONE if profile else TODO if p else WAIT, said, *offers))
    if p:
        out[-1]["actions"] = offers                                    # a choice made can be changed
    if empty:
        out[-1].update(asks="Which language will this project use?", why="It decides how your project is tested. The first task of your team will be to write the first tests.")
    signed = not broker.read_credential(broker.credential())[1]
    out.append(step("login", "Claude sign-in", DONE if signed else TODO, "stored for DTE only; agents never see it" if signed else
                    "not connected yet, or the computer was restarted since", act("Sign in to Claude", "login", terminal=True)))
    chosen = team.load(p.state) if p else {}
    cap, others = rules["api_max_usd"], sorted(({s["provider"] for e in chosen.values() for s in (e, *e["fallback"])} | {n for n, c in providers.load(p.state).items() if c["authorized"]}) - {"claude"}) if p else []
    spend = step("budget", "Spending limit", DONE if p else WAIT, (f"US$ {cap:g} for the whole project, at list price" if cap else "none: calls to Claude have no limit in US$")
                 + (f". Not covered: {', '.join(others)}, whose cost DTE cannot measure or limit" if others else ". Claude only") if p else "after the first commit")
    spend["actions"] = [act("Set the limit", "policy", "set", "api_max_usd", ask="US$ for the whole project, at list price, Claude only, such as 0.50 (0: no limit)")] if p else []
    out.append(spend)
    out.append(step("team", "Team", DONE, f"{len({e['provider'] for e in chosen.values()})} provider(s) in {len(chosen)} roles" if chosen else
                    "Claude in every role (change it in Team)"))
    return p, out


def spending(name, adapter, cap):
    """What DTE knows, and can stop, of what a provider costs."""
    if name == "claude":
        return f"measured; stops at US$ {cap:g}" if cap else "measured; no limit set"
    return "US$ not measured, no limit (tokens as it reports)" if "usage" in adapter.capabilities else "not measured, no limit"


def qualified(state, name, cfg, down, cap=0):
    """What can be said of one provider without running it on anything."""
    spec, adapter = providers.SPECS[name], providers.adapter(name, cfg.get("model"), state)
    there, why = adapter.availability()
    signed = None if name in ("claude", "ollama") or not adapter.discover() else bool(providers.login(state, name)) if state else None
    if name == "claude":
        signed = not broker.read_credential(broker.credential())[1]
        there, why = (there, why) if not there or signed else (False, "not signed in: `dte login`")
    entry = down.get(name)
    paused = bool(entry and (entry["until"] is None or entry["until"] > time.time()))
    return {"id": name, "label": spec.label, "installed": bool(adapter.discover()), "signed_in": signed, "ready": there and not paused, "why": f"paused: {entry['class']}" if paused else why,
            "authorized": bool(cfg["authorized"]), "protection": spec.protection, "attended": spec.attended, "evidence": spec.evidence,
            "models": (names := providers.offered(name))[0], "models_from": names[1], "login": ["login"] if name == "claude" else ["provider", "login", name] if name in SIGN_IN else [],
            "spending": spending(name, adapter, cap), "onboarding": spec.onboarding, "usage": "usage" in adapter.capabilities}


def projects():
    """Every project this computer has a state for, the latest first."""
    out = []
    for marker in state_base().glob("*/project.json"):
        try:
            repo = json.loads(marker.read_text())["repo"]
            m = mission.load(marker.parent) or {}
            at = max(f.stat().st_mtime for f in (marker, marker.parent / "state.json") if f.exists())
        except (OSError, ValueError, KeyError, TypeError):
            continue
        out.append({"repo": repo, "state": str(marker.parent), "exists": Path(repo).is_dir(), "at": at, "mission": m.get("id", ""), "phase": m.get("phase", "")})
    return sorted(out, key=lambda x: -x["at"])


def exposes(root, settings):
    """The providers a preset would begin to use although an agent can read their login."""
    def of(preset):
        used = {s["provider"] for e in preset.values() for s in (e, *e.get("fallback", []))}
        return sorted(providers.SPECS[n].label for n in used if n in providers.SPECS and providers.SPECS[n].protection != providers.BROKERED and not settings[n]["authorized"])
    return {name: of(preset) for name, preset in team.presets(root).items()}


def quick(root, cap):
    """The presets a person is offered first, in words and with the public price of what they use."""
    def price(model):
        name = max((k for k in prices.PRICES if k.startswith(f"{model}-")), key=lambda k: [int(x) for x in k.split("-")[1:]])
        first, *_, last = prices.PRICES[name]
        return f"{model} US$ {first:g} in, {last:g} out"
    out, known = [], team.presets(root)
    for key, (label, about) in team.QUICK.items():
        if known[key] != team.BUILTIN[key]:                            # the owner's own preset has this name: these words are not about it
            continue
        seats = {r: f"{e['provider']}{':' + e['model'] if e['model'] else ''}" for r, e in known[key].items()}
        used = sorted({e["model"] for e in known[key].values() if e["provider"] == "claude" and e["model"]})
        costs = [price(m) for m in used if any(k.startswith(f"{m}-") for k in prices.PRICES)]
        out.append({"id": key, "label": label, "about": about, "seats": seats, "prices": "; ".join(costs) + " (per million tokens, list price)" if costs else "N/A"})
    return out


def origin(where, p):
    """"earlier": a project of a version before this one, whose owner was not told yet; "project"; "existing": files, but no project; "empty"."""
    if p:
        return "project" if p.version() else "earlier"
    try:
        return "existing" if any(f.name != ".git" for f in Path(where).iterdir()) else "empty"
    except OSError:
        return "empty"


def state(where):
    """Everything the screen needs besides the state directory itself."""
    p, found = steps(where)
    root = p.state if p else state_base() / "none"
    down = Store(p.state).load().get("down", {}) if p else {}
    settings, cap = providers.load(root), policy.load(root)["api_max_usd"]
    return {"repo": str(p.repo) if p else str(where), "state": str(p.state) if p else "", "ready": all(s["state"] == DONE for s in found), "steps": found,
            "providers": [qualified(root, n, c, down, cap) for n, c in settings.items()], "roles": list(team.ROLES),
            "origin": origin(where, p), "cap": cap, "quick": quick(root, cap),
            "team": team.load(root), "presets": list(team.presets(root)), "exposes": exposes(root, settings), "max_text": mission.MAX_TEXT, "projects": projects(),
            "mission": {k: v for k, v in (mission.load(p.state) or {}).items() if k in ("id", "phase", "questions", "why", "kind")} if p else {}}


def sign_in(state, name):
    """The official sign-in of one CLI, into a home that is DTE's: nothing of the owner's HOME, keyring or other logins is there."""
    if name == "claude":
        raise Refused("for Claude: `dte login`")
    if name == "codex":
        raise Refused("Codex keeps one sign-in, your own: run `codex login` (or open `codex`) in a terminal. DTE shows that file to its agents read-only")
    if name not in SIGN_IN:
        raise Refused(f"{name} has no sign-in of its own")
    if not shutil.which(SIGN_IN[name][0]):
        raise Refused(f"{name} is not installed")
    home, own = Path.home().resolve(), providers.logins(state, name)
    own.mkdir(parents=True, exist_ok=True, mode=0o700)
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "TERM", "COLORTERM", "LANG", "LC_ALL", "TZ")}
    return subprocess.call(boxed(own, home, SIGN_IN[name]), env=keep)


def boxed(own, home, command):
    tools = [x for t in TOOLS if (home / t).exists() for x in ("--ro-bind", str(home / t), str(home / t))]
    keep = {k: os.environ[k] for k in ("PATH", "TERM", "COLORTERM", "LANG", "LC_ALL", "TZ") if k in os.environ}
    given = [x for k, v in {**keep, "HOME": str(home), "KILO_ACCOUNT_BACKEND": "file", "KIMI_DISABLE_TELEMETRY": "1", "KIMI_CODE_NO_AUTO_UPDATE": "1",
                            "AGY_CLI_DISABLE_AUTO_UPDATE": "true", "KILO_TELEMETRY_LEVEL": "off"}.items() for x in ("--setenv", k, v)]
    links = [x for n in ("bin", "sbin", "lib", "lib64") if os.path.islink(f"/{n}") for x in ("--symlink", os.readlink(f"/{n}"), f"/{n}")]
    return ["bwrap", "--die-with-parent", "--unshare-pid", "--unshare-ipc", "--clearenv", "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc", *links,
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run", "--tmpfs", "/var",
            "--ro-bind-try", "/run/systemd/resolve", "/run/systemd/resolve",
            "--bind", str(own), str(home), *tools, *given, "--chdir", str(home), "--", *command]
