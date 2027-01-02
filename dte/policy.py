"""What the owner allows in one project. Stored in its state directory: nothing global is changed, and no dialog of
any CLI is answered. Publishing and deploying are never granted: the sandbox holds no credential for them."""
import json, os, re, time
from pathlib import Path

from .project import holds_home

DEFAULTS = {"trusted": None, "read": [], "write": [], "agent_network": False, "check_network": False,
            "memory_max_mib": 4096, "tasks_max": 512,
            "subscription_only": True,
            "api_model": "", "api_max_requests": 500, "api_max_tokens": 20_000_000, "api_max_usd": 0}
SWITCHES, NUMBERS = ("agent_network", "check_network", "subscription_only"), ("memory_max_mib", "tasks_max", "api_max_requests", "api_max_tokens")
TEXTS, AMOUNTS = ("api_model",), ("api_max_usd",)
# never opened, neither directly nor through a parent directory
PRIVATE = (".ssh", ".gnupg", ".aws", ".config", ".claude", ".claude.json", ".codex", ".docker", ".kube", ".netrc",
           ".git-credentials", ".devteam", ".devteam-elastic", ".local/share/keyrings",
           ".gemini", ".kimi-code", ".local/share/opencode", ".local/share/kilo", ".local/share/kilo-uts", ".local/state/dte/logins")


def load(state):
    """A broken file raises: it must not silently widen or lift anything."""
    try:
        return {**DEFAULTS, **json.loads((Path(state) / "policy.json").read_text())}
    except FileNotFoundError:
        return dict(DEFAULTS)


def _save(state, current):
    Path(state).mkdir(parents=True, exist_ok=True)
    tmp = Path(state) / "policy.tmp"
    tmp.write_text(json.dumps(current, indent=1))
    tmp.replace(Path(state) / "policy.json")


def trust(state, repo, revoke=False):
    repo = Path(repo).resolve()
    if not revoke and holds_home(repo):
        raise ValueError(f"{repo} is or contains HOME: it is never trusted as a project")
    _save(state, {**load(state), "trusted": None if revoke else {"repo": str(repo), "at": round(time.time())}})


def allow(state, kind, path):
    """Give agents and checks one more directory: `read` or `write`."""
    home = Path.home().resolve()
    target = Path(os.path.expanduser(path)).resolve()
    base = Path(os.environ.get("XDG_STATE_HOME") or home / ".local/state").resolve()
    private = [home / p for p in PRIVATE] + [base]
    if target == Path("/") or home.is_relative_to(target):
        raise ValueError(f"{target} is or contains HOME")
    if any(target.is_relative_to(p) or p.is_relative_to(target) for p in private):
        raise ValueError(f"{target} holds, or is inside, credentials or DTE state")
    current = load(state)
    _save(state, {**current, kind: sorted({*current[kind], str(target)})})


def set_value(state, key, value):
    if key in SWITCHES and value in ("on", "off"):
        new = value == "on"
    elif key in NUMBERS and value.isdigit():
        new = int(value)
    elif key in AMOUNTS and re.fullmatch(r"\d+(\.\d+)?", value):
        new = float(value)
    elif key in TEXTS:
        new = value
    else:
        raise ValueError(f"{', '.join(SWITCHES)} take on|off; {', '.join(NUMBERS + AMOUNTS)} a number (0 lifts the limit); "
                         f"{', '.join(TEXTS)} a model name (empty lifts it)")
    _save(state, {**load(state), key: new})
