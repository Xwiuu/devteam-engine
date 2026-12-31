"""Provider adapter contract and registry. An adapter never claims what was not verified on this host: only Claude
has resume, usage and failure signals. Start arguments of the others come from their `--help` (docs/dte-s06)."""
import json, shutil, subprocess
from pathlib import Path


class Adapter:
    name, binary, capabilities = "", "", frozenset()
    model_flag, prompt_flag = "--model", ""
    writable_flag = ""          # for CLIs with their own sandbox: how to open the directories a worker must write

    def __init__(self, model=None):
        self.model = model

    def executable(self):
        return self.binary

    def discover(self):
        return shutil.which(self.executable())

    def version(self):
        """Runs the CLI: call only for a provider the owner authorized."""
        if not self.discover():
            return None
        try:
            r = subprocess.run([self.executable(), "--version"], capture_output=True, text=True, timeout=20,
                               stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            return None
        lines = r.stdout.strip().splitlines()
        return lines[-1] if r.returncode == 0 and lines else None

    def availability(self):
        """Installed or not. Login is not probed (it would mean reading credentials): it fails at run time."""
        return (True, "") if self.discover() else (False, "not installed")

    def worker(self, session, prompt, resume, writable=(), model=None):
        model = [self.model_flag, model or self.model] if model or self.model else []
        extra = [x for path in writable if self.writable_flag for x in (self.writable_flag, str(path))]
        return [self.executable(), *extra, *model, *([self.prompt_flag] if self.prompt_flag else []), prompt]

    def has_session(self, session):
        return False

    def ended(self, session, since):
        """What the CLI itself reported when an API error ended the turn: nothing retries any more. None if unknown."""
        return None

    def failure(self, session, since):
        return None

    def finished_at(self, session):
        """When this session ended its last turn on its own accord, or None: it is working, it failed, or that is not known."""
        return None

    def failed_at(self, session):
        """When the error that `failure` reports was written, or None when that is not known."""
        return None

    def structured(self):
        """Whether the CLI itself can hold an answer to a JSON schema."""
        return False

    def usage(self, session):
        return None

    def progress(self, session):
        return 0

    def loaded_skills(self, session):
        return []

    def shutdown(self, targets, terminate):
        return terminate(targets)


def _cli(name, prompt_flag="", interactive=True, worker=True, binary=None, writable_flag=""):
    capabilities = frozenset(["worker"] * worker + ["interactive"] * (worker and interactive))
    return type(name.title(), (Adapter,), {"name": name, "binary": binary or name, "prompt_flag": prompt_flag,
                                           "writable_flag": writable_flag,
                                           "capabilities": capabilities})


CLIS = {"codex": _cli("codex", writable_flag="--add-dir"), "kilo": _cli("kilo", "--prompt"), "opencode": _cli("opencode", "--prompt"),
        "kimi": _cli("kimi", "--prompt", interactive=False), "agy": _cli("agy", "--prompt-interactive"),
        "ollama": _cli("ollama", worker=False)}          # a model server, not an agent that edits and runs

DEFAULTS = {name: {"authorized": name == "claude", "priority": priority} for name, priority in
            (("claude", 0), ("codex", 1), ("kilo", 2), ("opencode", 3), ("kimi", 10), ("agy", 11), ("ollama", 20))}
SETTINGS = ("authorized", "priority", "model", "max_workers", "memory_mib", "budget_output_tokens", "fallback_rank")


def adapter(name, model=None, state=None):
    if name == "claude":
        from .claude import Claude
        return Claude(model or "sonnet", state)
    return CLIS[name](model)


def _stored(state):
    try:
        return json.loads((Path(state) / "providers.json").read_text())
    except FileNotFoundError:
        return {}


def load(state):
    """{name: settings} in registry order. A broken file raises: it must not silently authorize or forbid."""
    stored = _stored(state)
    return {name: {**base, **stored.get(name, {})} for name, base in DEFAULTS.items()}


def save(state, name, **settings):
    if name not in DEFAULTS:
        raise ValueError(f"unknown provider: {name}")
    if bad := sorted(set(settings) - set(SETTINGS)):
        raise ValueError(f"unknown setting: {bad}")
    stored = _stored(state)
    stored[name] = {**stored.get(name, {}), **settings}
    tmp = Path(state) / "providers.tmp"
    tmp.write_text(json.dumps(stored, indent=1))
    tmp.replace(Path(state) / "providers.json")
