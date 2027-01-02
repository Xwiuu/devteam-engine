"""Where a folder stands on its way to a first mission, as data: each step with its state and the one command that settles it. `dte tui`
shows it and runs those commands; it decides nothing itself. Looking changes nothing and calls no provider."""
import contextlib, json, os, shutil, subprocess, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import bootstrap, broker, guard, mission, policy, profiles, providers, sandbox, subscription, team
from .project import Project, ProjectError, base as state_base, holds_home
from .sandbox import TOOLS
from .store import Store, read_regular

DONE, TODO, WAIT = "done", "todo", "wait"          # wait: an earlier step comes first
SIGN_IN = {"agy": ["agy", "login", "--no-browser"], "kimi": ["kimi", "login", "--region", "global"],
           "opencode": ["opencode", "auth", "login"], "kilo": ["kilo", "account", "login"]}


# what each step asks, and why, for somebody who never read the documentation
ASKS = {
    "tools": ("Your computer needs a little preparation", "Your team runs on a few programs. Install what is missing in another terminal, then come back and check again."),
    "repository": ("Let's create your project here", "Everything your team makes is kept in Git, so that any change can be looked at and undone. This creates the repository."),
    "commit": ("Let's save a starting point", "All work is compared with a first commit. Yours will hold the files that are here now."),
    "project": ("This folder needs your attention", ""),
    "trust": ("Do you trust this folder?", "Agents will run its code, inside a sandbox that hides your other files. Say yes only to code you wrote or looked at."),
    "tests": ("The tests of this project cannot run yet", "No work is accepted until your tests pass, and DTE runs them itself. The language and the commands are read from your files; this is the one thing they do not settle."),
    "team": ("Who should be on your team?", "Each role can have its own provider, model and substitute. Change any of them, then use the team."),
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


def unprepared(rules, used=("claude",)):
    """What this computer lacks to run a team: the same things `dte start` refuses for, each with what to do."""
    claude = os.environ.get("DTE_CLAUDE_BIN", "claude")
    out = [f"install {INSTALL.get(t, t)}" for t in ("git", "herdr", *([claude] if "claude" in used else [])) if not shutil.which(t)]
    if not guard.available():
        out.append("bubblewrap cannot confine agents here: install it (package `bubblewrap`), or allow unprivileged user namespaces")
    if (rules["memory_max_mib"] or rules["tasks_max"]) and not sandbox.limits_available():
        out.append("systemd cannot limit the memory of agents here: sign in to a normal user session, where `systemctl --user` works")
    hooks = Path.home() / ".claude/settings.json"
    if hooks.exists() and "herdr-agent-state" in hooks.read_text(errors="replace"):
        out.append("Herdr's Claude integration resumes sessions on its own: uninstall it in Herdr's settings")
    return out


def tests(p, found):
    """How the project is tested. Its own files say it, or the CTO decides it from the mission; a person is asked only what neither can know."""
    profile, root = profiles.load(p.state) if p else None, Path(found["root"])
    own = act("Another command ...", "setup", "tests", ask="The command that runs your tests. It has to write a JUnit XML report to \"$DTE_REPORT\"",
              flag="--tests", then="Which files are tests? As globs, such as tests/* or spec/*.rb")
    if not p:
        return step("tests", "Language and tests", WAIT, "after the first commit")
    if profile and not profile.get("auto"):
        files, said, settled = bootstrap.git(root, "ls-files").split("\n"), f"{profile['name']}, chosen by you: {profile['test']}", DONE
        if profiles.untested(profile, files):
            package = (read_regular(root / "package.json") or b"").decode(errors="replace")
            if other := profiles.unclaimed(profile, files, package):
                said, settled = f"{other}, which {profile['name']} does not run", TODO
            else:
                said += "  (no tests yet: the first task of the first mission has to bring them)"
        offers = [act("Detect it from the files again", "profile", "clear"), own]
    else:
        seen, offers = bootstrap.found(root), [own]
        langs = ", ".join(seen["languages"])
        if seen["empty"]:
            settled, said = DONE, "an empty project: the CTO chooses the language from your mission, and the first task brings the first tests"
        elif seen["ask"]:
            settled, said = TODO, seen["ask"]
        elif seen["missing"]:
            settled, said = TODO, seen["missing"]
        else:
            files = bootstrap.git(root, "ls-files").split("\n")
            settled, said = DONE, f"{langs}, found in your files" + (f". No tests in: {', '.join(seen['left'])}" if seen["left"] else "")
            said += ". No tests yet: the first task of the first mission brings them" if profiles.untested(seen["profile"], files) else ""
    out = step("tests", "Language and tests", settled, said, *offers)
    out["actions"] = offers                                        # a choice made can be changed
    return out


def steps(where):
    found, out, disabled = bootstrap.look(where), [], []
    known, chosen = {"memory_max_mib": 0, "tasks_max": 0}, team.default(state_base() / "none")      # without a project, nobody set or lifted a limit yet
    with contextlib.suppress(ProjectError):
        here = Project.open(where).state
        disabled = team.unwelcome(here)
        known, chosen = policy.load(here), team.load(here) or ({} if disabled or (here / "team.json").exists() else chosen)
    lacks = unprepared(known, named(chosen) if chosen else ())
    out.append(step("tools", "Programs", TODO if lacks else DONE, "; ".join(lacks) or "git, herdr and bubblewrap"))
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
    out.append(tests(p, found))
    begun = bool(p and (mission.load(p.state) or not p.version() or (p.state / "settings.json").exists() or (p.state / "team.json").exists()))      # it already worked without one
    settled = bool(team.load(p.state) if p else {})
    said = f"{len(named(chosen))} provider(s) in {len(chosen)} roles" + ("" if settled else ", your default team") if chosen else f"your default team uses {', '.join(disabled)}, disabled in this project: choose who works here" if disabled else "Claude in every role, as before (change it in Team)" if begun else "nobody was chosen yet"
    out.append(step("team", "Team", WAIT if not p else DONE if chosen or (begun and not disabled) else TODO, said if p else "after the first commit"))
    for name in leads(chosen) if chosen else ["claude"] if begun else []:
        label, signed = providers.SPECS[name].label, connected(p.state if p else state_base() / "none", name, rules["subscription_only"])
        one = step("login" if name == "claude" else f"login-{name}", f"{label} sign-in", DONE if signed else TODO, "stored for DTE only; agents never see it" if signed and name == "claude" else
                   "connected" if signed else "not connected yet", *([act(f"Sign in to {label}", *sign_in_args(name), terminal=True)] if sign_in_args(name) else []))
        if name != "claude":
            one.update(asks=f"Connect your {label} account", why="Its own sign-in opens, once for all your projects. It is kept in a folder of its own, apart from your other logins." if sign_in_args(name) else
                       f"Its sign-in is the one of this computer. In another terminal: {providers.SPECS[name].onboarding}. Then check again.")
        out.append(one)
    only = rules["subscription_only"]
    said = ("plans only: no API key, no credits. At the limit of a plan a substitute takes over, or the work waits for its renewal. DTE stops before Claude's limit, but only you can "
            "make extra usage impossible: turn it off in your Claude and Antigravity accounts") if only else "API keys and credits are allowed, as you set"
    out.append(step("plan", "Subscription only", DONE, said))
    out[-1]["actions"] = [] if only or not p else [act("Use only subscriptions", "policy", "set", "subscription_only", "on")]
    if p and rules["api_max_usd"]:
        out.append(step("budget", "Older limit", DONE, f"calls to Claude stop at US$ {rules['api_max_usd']:g} at list price, as an earlier version set"))
        out[-1]["actions"] = [act("Remove it", "policy", "set", "api_max_usd", "0", warn="only your plan's own limits hold then")]
    return p, out


def named(entries):
    """Every provider a team names."""
    return {s["provider"] for e in entries.values() for s in (e, *e["fallback"])}


def leads(entries):
    """The providers a mission begins with: the first choices of the roles that it starts on its own."""
    return sorted({entries[r]["provider"] for r in team.WORKING})


def sign_in_args(name):
    return ["login"] if name == "claude" else ["provider", "login", name] if name in SIGN_IN else []


def connected(state, name, plan=True):
    """Is this provider signed in where DTE uses it?"""
    if name == "claude":
        token, _ = broker.read_credential(broker.credential())
        return bool(token) and (not plan or token.startswith(broker.PLAN_TOKEN))
    return bool(providers.login(state, name))


STATES = ("Ready", "Login required", "Not installed", "Restricted", "Unavailable")


def qualified(state, name, cfg, down, plan=True):
    """What can be said of one provider without running it on anything: one of STATES and why, its account, and what is left of its plan."""
    spec, adapter = providers.SPECS[name], providers.adapter(name, cfg.get("model"), state)
    installed = bool(adapter.discover())
    signed = connected(state, name, plan) if installed and name != "ollama" else None
    who = subscription.account(name) if installed and name in subscription.ASK else {}
    entry = down.get(name)
    paused = bool(entry and (entry["until"] is None or entry["until"] > time.time()))
    left = subscription.quota(name, state, wait=True) if signed and name not in subscription.NEVER else {}
    there, why = adapter.availability() if installed else (False, "")
    if not installed:
        said, why = "Not installed", f"install it, then sign in: `{spec.onboarding}`" if spec.onboarding else "not on this computer"
    elif name == "ollama":
        said, why = "Unavailable", spec.attended or "it runs models of this computer, not an agent of a team"
    elif plan and name in subscription.NEVER:
        said, why = "Unavailable", subscription.NEVER[name] + (f" ({who['why']})" if who.get("why") else "")
    elif not signed:
        said = "Login required"
        here = f"signed in on this computer{' (plan ' + who['plan'] + ')' if who.get('plan') else ''}; DTE needs a sign-in of its own, once for all projects" if who.get("signed") and sign_in_args(name) else "not signed in"
        why = who["why"] if who.get("kind") == "api" else here
    elif paused:
        said, why = "Unavailable", f"paused: {entry['class']}" + (f", until {subscription.when(entry['until'])}" if entry["until"] else "")
    elif not there:
        said = "Unavailable"
    else:
        said, why = ("Restricted", spec.attended) if spec.attended else ("Ready", "")
    return {"id": name, "label": spec.label, "installed": installed, "signed_in": signed, "state": said, "ready": said in ("Ready", "Restricted"), "why": why,
            "account": who.get("kind", ""), "on_computer": who.get("kind") == "subscription", "plan": left.get("plan") or who.get("plan", ""), "windows": left.get("windows", []), "asked_at": left.get("at"),
            "authorized": bool(cfg["authorized"]), "protection": spec.protection, "attended": spec.attended, "evidence": spec.evidence,
            "models": (names := providers.offered(name))[0], "models_from": names[1], "login": sign_in_args(name), "onboarding": spec.onboarding, "usage": "usage" in adapter.capabilities}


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
    settings, rules = providers.load(root), policy.load(root)
    with ThreadPoolExecutor(8) as pool:                            # each one asks its own CLI
        known = list(pool.map(lambda n: qualified(root, n, settings[n], down, rules["subscription_only"]), settings))
    kept = team.default(root)
    return {"repo": str(p.repo) if p else str(where), "state": str(p.state) if p else "", "ready": all(s["state"] == DONE for s in found), "steps": found,
            "providers": known, "roles": list(team.ROLES), "working": list(team.WORKING), "origin": origin(where, p), "cap": rules["api_max_usd"], "subscription_only": rules["subscription_only"],
            "team": team.load(root), "default_team": kept, "proposal": team.propose({x["id"]: x["state"] for x in known}, {x["id"] for x in known if x["on_computer"]}),
            "presets": team.presets(root), "exposes": exposes(root, settings), "max_text": mission.MAX_TEXT, "projects": projects(),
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
