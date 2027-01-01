"""Where a folder stands on its way to a first mission, as data: each step with its state and the one command that settles it. `dte tui`
shows it and runs those commands; it decides nothing itself. Looking changes nothing and calls no provider."""
import json, os, shutil, subprocess, time
from pathlib import Path

from . import bootstrap, broker, guard, mission, policy, profiles, providers, team
from .project import Project, ProjectError, base as state_base
from .sandbox import TOOLS
from .store import Store, read_regular

DONE, TODO, WAIT = "done", "todo", "wait"          # wait: an earlier step comes first
SIGN_IN = {"agy": ["agy", "login", "--no-browser"], "kimi": ["kimi", "login", "--region", "global"],
           "opencode": ["opencode", "auth", "login"], "kilo": ["kilo", "auth", "login"]}


class Refused(ValueError): pass


def step(key, title, state, detail, *actions):
    """An action: {"label", "args": of `dte`, "terminal": it needs the screen, "input": what the person types is added at the end}."""
    return {"id": key, "title": title, "state": state, "detail": detail, "actions": list(actions) if state == TODO else []}


def act(label, *args, terminal=False, ask="", warn=""):
    return {"label": label, "args": list(args), "terminal": terminal, "ask": ask, "warn": warn}


def steps(where):
    found, out = bootstrap.look(where), []
    missing = [t for t in ("git", "herdr", os.environ.get("DTE_CLAUDE_BIN", "claude")) if not shutil.which(t)]
    confined = guard.available()
    out.append(step("tools", "Programs", TODO if missing or not confined else DONE,
                    f"install: {', '.join(missing)}" if missing else "git, herdr, claude and bubblewrap" if confined else
                    "bubblewrap cannot confine agents here: install it, or allow unprivileged user namespaces"))
    out.append(step("repository", "Git repository", DONE if found["repository"] else TODO, found["root"] if found["repository"] else
                    f"{found['root']} is not a Git repository", act("Create one here", "new", found["root"])))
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
                    "agents may run this repository's code, confined" if rules["trusted"] else
                    "agents will run the code of this repository, inside the sandbox: only you can allow that",
                    act("Trust this repository", "setup", "trust", warn="agents will run its code, confined")))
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
    offers.append(act("Another command", "setup", "tests", ask="test command writing JUnit XML to \"$DTE_REPORT\" ;; test files, as globs"))
    out.append(step("tests", "Tests", DONE if profile else TODO if p else WAIT, said, *offers))
    signed = not broker.read_credential(broker.credential())[1]
    out.append(step("login", "Claude sign-in", DONE if signed else TODO, "stored for DTE only; agents never see it" if signed else
                    "the official `claude setup-token` in your browser; the token stays outside the sandbox", act("Sign in", "login", terminal=True)))
    chosen = team.load(p.state) if p else {}
    out.append(step("team", "Team", DONE, f"{len({e['provider'] for e in chosen.values()})} provider(s) in {len(chosen)} roles" if chosen else
                    "Claude in every role (change it in Team)"))
    return p, out


def qualified(state, name, cfg, down):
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
            "models": list(spec.models), "login": ["login"] if name == "claude" else ["provider", "login", name] if name in SIGN_IN else [],
            "onboarding": spec.onboarding, "usage": "usage" in adapter.capabilities}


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


def state(where):
    """Everything the screen needs besides the state directory itself."""
    p, found = steps(where)
    root = p.state if p else state_base() / "none"
    down = Store(p.state).load().get("down", {}) if p else {}
    settings = providers.load(root)
    return {"repo": str(p.repo) if p else str(where), "state": str(p.state) if p else "", "ready": all(s["state"] == DONE for s in found), "steps": found,
            "providers": [qualified(root, n, c, down) for n, c in settings.items()], "roles": list(team.ROLES),
            "team": team.load(root), "presets": list(team.presets(root)), "max_text": mission.MAX_TEXT, "projects": projects(),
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
