"""Provider adapter contract and registry. Claude has an adapter of its own (claude.py). The others run headless, through agent_run.py,
with arguments from their documentation and `--help`; what was proven here and what only simulated is in `SPECS` and docs/guide/providers.md."""
import json, os, re, shutil, subprocess, time
from pathlib import Path
from typing import NamedTuple

from . import failure
from .store import read_regular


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

    def wrong_model(self, session):
        return ""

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

    def availability(self, model=None):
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


RUNNER = Path(__file__).with_name("agent_run.py")
RECORDS = "dte-session"                     # directory, in the CLI's own home of each agent, where agent_run.py keeps what it reported
BROKERED, EXPOSED = "brokered", "exposed"   # the login never enters the sandbox | the agent could read its own provider's login


class Spec(NamedTuple):
    """What is known about one provider. Sources and dates: docs/guide/providers.md."""
    label: str
    protection: str = EXPOSED
    hosts: tuple = ()           # where its CLI may go; nothing else is reachable
    onboarding: str = ""        # what a person does once, when the login of this computer cannot be used safely
    attended: str = ""          # why no mission may run it on its own
    evidence: str = "simulated"  # how far this was proven here: real | simulated
    models: tuple = ()          # names its documentation gives today; any other is asked of the CLI
    account: str = ""           # files of a login, under the home of its CLI: looked for, never opened


KIMI_TERMS = ("the vendor allows Kimi Code subscriptions for interactive use only "
              "(https://www.kimi.com/code/docs/en/kimi-code/community-guidelines.html): a person has to be at its terminal")
SPECS = {
    "claude": Spec("Claude Code", BROKERED, ("api.anthropic.com",), "dte login", evidence="real", models=("opus", "sonnet", "haiku")),
    # its own login file, read-only and never renewed from here: auth.openai.com is left out on purpose, or a renewal inside would void the owner's
    "codex": Spec("Codex", EXPOSED, ("chatgpt.com",), "codex login",
                  models=("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"), account=".codex/auth.json"),
    "agy": Spec("Antigravity", EXPOSED, ("daily-cloudcode-pa.googleapis.com", "cloudcode-pa.googleapis.com", "aicode.googleapis.com",
                                         "oauth2.googleapis.com"), "dte provider login agy",
                models=("gemini-4-neon-medium", "gemini-4-carbon-medium", "gemini-4-hydrogen-medium", "gemini-helium-medium"),
                account=".gemini/antigravity-cli/antigravity-oauth-token"),
    "kimi": Spec("Kimi Code", EXPOSED, ("api.kimi.ai", "auth.kimi.ai", "api.kimi.com", "auth.kimi.com"), "dte provider login kimi", KIMI_TERMS,
                 models=("kimi-code/k3.1-pro",), account=".kimi-code/credentials/*.json"),
    "opencode": Spec("OpenCode", EXPOSED, ("opencode.ai", "models.dev"), "dte provider login opencode", account=".local/share/opencode/auth.json"),
    "kilo": Spec("Kilo Code", EXPOSED, ("api.kilo.ai", "ai-gateway.kilo.ai", "uts.kiloapps.io", "kilo.ai", "app.kilo.ai", "models.dev"), "dte provider login kilo", account=".local/share/kilo-uts/*"),
    "ollama": Spec("Ollama", attended="it serves models and is not an agent: it cannot edit files or run commands by itself"),
}


def logins(state, name):
    """The home of the sign-in made for DTE (`dte provider login`), shared by the projects of this computer."""
    return Path(state).parent / "logins" / name


def login(state, name):
    """The login files of a provider as {name inside its home: file}, never opened. Codex: the owner's own. Others: the one made for DTE."""
    spec = SPECS[name]
    if not spec.account:
        return {}
    root = Path.home() if name == "codex" else logins(state, name)
    return {str(f.relative_to(root)): f for f in sorted(root.glob(spec.account)) if f.is_file() and not f.is_symlink()}


def sane(record):
    """An agent's record with only values of the kind they claim to be: what is not one is as if it had not been reported."""
    counted = lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 1 << 50
    out = dict(record)
    at = out.pop("at", None)
    if isinstance(at, (int, float)) and not isinstance(at, bool) and 0 < at <= time.time() + 60:       # nan and infinity are neither
        out["at"] = at
    tokens = out.get("tokens")
    out["tokens"] = {k: v for k, v in tokens.items() if counted(v)} if isinstance(tokens, dict) else {}
    if isinstance(error := out.get("error"), dict):
        out["error"] = {"text": str(error.get("text") or "")[:4000], "code": error["code"] if isinstance(error.get("code"), str) else "",
                        "status": error["status"] if counted(error.get("status")) else None}
    return out


def offered(name):
    """(models a person may choose, where the names come from). Codex keeps, beside its login, the list its own account was last given: only names
    are read there. Nobody else here says it without being run, so theirs are the names of their documentation."""
    if name == "codex":
        try:
            found = json.loads(read_regular(Path.home() / ".codex/models_cache.json") or b"")["models"]
            names = [m["slug"] for m in found if m.get("visibility") == "list" and re.fullmatch(r"[A-Za-z0-9][\w.-]{0,60}", m["slug"])]
            if names:
                return names[:20], "account"
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            pass
    from . import subscription
    if name in ("agy", "kimi") and (names := subscription.models(name)):
        return names, "account"
    return list(SPECS[name].models), "documentation"


class Headless(Adapter):
    """A CLI started once per turn, whose JSON output agent_run.py turns into one record. It ends with its turn, never asks, and the
    boundary is the sandbox around it: its own permission questions are off."""
    capabilities = frozenset({"worker", "interactive", "resume", "usage", "review"})
    state = None

    def __init__(self, model=None, state=None):
        super().__init__(model)
        self.state = Path(state) if state else None

    def record(self, session):
        for path in self.state.glob(f"agent-home/*/{self.name}/{RECORDS}/{session}.json") if self.state else ():
            try:
                found = json.loads(read_regular(path) or b"")          # the agent can write it
                if isinstance(found, dict):
                    return sane(found)
            except (ValueError, RecursionError):
                continue
        return {}

    def native(self, session):
        """The name its own CLI gave to this session: no CLI here lets anybody choose it."""
        found = self.record(session).get("native")
        return found if isinstance(found, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{5,80}", found) else ""

    def has_session(self, session):
        return bool(self.native(session))

    def availability(self, model=None):
        from . import policy, subscription                         # they read this module too
        if not self.discover():
            return False, "not installed"
        plans = self.state and policy.load(self.state)["subscription_only"]
        if plans and self.name in subscription.NEVER:             # a sign-in would not change it
            return False, subscription.NEVER[self.name]
        if self.state and SPECS[self.name].account and not login(self.state, self.name):
            return False, f"not signed in: `{SPECS[self.name].onboarding}`"
        if plans and (why := subscription.refusal(self.name, self.state, model or self.model)):
            return False, why
        return True, ""

    def command(self, prompt, native, model, writable):
        """(command line, what goes to its stdin)."""
        raise NotImplementedError

    def _run(self, session, prompt, resume, writable=(), model=None):
        native = self.native(session) if resume else ""
        if resume:
            prompt = "You were interrupted. Check what is already done, then finish.\n" + prompt
        command, said = self.command(prompt, native, model or self.model, [str(w) for w in writable])
        return ["/usr/bin/python3", "-I", str(RUNNER), self.name, session, said, "--", *command]

    def worker(self, session, prompt, resume, writable=(), model=None):
        return self._run(session, prompt, resume, writable, model)

    def reviewer(self, session, prompt, resume=False, schema=None):
        return self._run(session, prompt, bool(resume))

    def role(self, session, role, resume):
        """The CLI's own screen, for a person: nothing is asked of it until somebody types."""
        return [self.executable(), *self.screen(), *([self.model_flag, self.model] if self.model else [])]

    def screen(self):
        return []

    def _error(self, session, since):
        r = self.record(session)
        if r.get("state") != "FAILED" or not isinstance(r.get("error"), dict) or not isinstance(r.get("at"), (int, float)) or r["at"] < since:
            return None
        return r

    def failure(self, session, since):
        r = self._error(session, since)
        return failure.classify_text(r["error"].get("code"), r["error"].get("status"), r["error"].get("text")) if r else None

    def ended(self, session, since):
        return self._error(session, since)

    def wrong_model(self, session):
        """What the provider said when it does not know the model it was given, or ""."""
        said = (self._error(session, 0) or {}).get("error", {}).get("text", "")
        return said[:200] if failure.NO_MODEL.search(said) else ""

    def failed_at(self, session):
        r = self._error(session, 0)
        return r["at"] if r else None

    def finished_at(self, session):
        r = self.record(session)
        return r["at"] if r.get("state") == "FINISHED" and isinstance(r.get("at"), (int, float)) else None

    def progress(self, session):
        at = self.record(session).get("at")
        return int(at * 10) if isinstance(at, (int, float)) else 0

    def usage(self, session):
        t = self.record(session).get("tokens")
        if not isinstance(t, dict) or not t:
            return None
        return {f"{k}_tokens": v for k in ("input", "output", "cache_write", "cache_read") if isinstance(v := t.get(k), int)} or None


class Codex(Headless):
    name = binary = "codex"

    def command(self, prompt, native, model, writable):        # permissions come from the config.toml that sandbox.py writes
        return ["codex", "exec", *(["resume"] if native else []), "--json", "--skip-git-repo-check",
                *(["--model", model] if model else []), *([native] if native else []), "-"], prompt


PLAN_ONLY = json.dumps({"useG1Credits": False})          # AI credits are never spent: https://antigravity.google/docs/cli/reference


class Agy(Headless):
    name = binary = "agy"

    def screen(self):
        return ["--no-server", "--settings", PLAN_ONLY]

    def command(self, prompt, native, model, writable):
        extra = [x for path in writable for x in ("--add-dir", path)]
        return ["agy", "--no-server", *extra, *(["--model", model] if model else []), *(["--conversation", native] if native else []),
                "--dangerously-skip-permissions", "--settings", PLAN_ONLY, "--output-format", "stream-json", f"--print={prompt}"], ""


class Opencode(Headless):
    name = binary = "opencode"

    def command(self, prompt, native, model, writable):
        return [self.binary, "run", "--format", "json", "--auto", *(["--model", model] if model else []),
                *(["--session", native] if native else [])], prompt


class Kilo(Opencode):
    name = binary = "kilo"


class Kimi(Adapter):
    """Its screen, for a person. It has no first prompt and no mission starts it (KIMI_TERMS)."""
    name = binary = "kimi"
    capabilities = frozenset({"interactive"})

    def role(self, session, role, resume):
        return ["kimi", *(["-m", self.model] if self.model else [])]


class Ollama(Adapter):
    name = binary = "ollama"


CLIS = {"codex": Codex, "kilo": Kilo, "opencode": Opencode, "kimi": Kimi, "agy": Agy, "ollama": Ollama}


def provider_of(argv):
    """Which provider's CLI this command line starts, or ""."""
    argv = [str(a) for a in argv]
    if str(RUNNER) in argv[:3]:
        return argv[argv.index(str(RUNNER)) + 1]
    name = os.path.basename(argv[0]) if argv else ""
    if name == os.path.basename(os.environ.get("DTE_CLAUDE_BIN", "claude")):
        return "claude"
    return name if name in CLIS else ""


DEFAULTS = {name: {"authorized": name == "claude", "priority": priority} for name, priority in
            (("claude", 0), ("codex", 1), ("kilo", 2), ("opencode", 3), ("kimi", 10), ("agy", 11), ("ollama", 20))}
SETTINGS = ("authorized", "priority", "model", "max_workers", "memory_mib", "budget_output_tokens", "fallback_rank", "hosts")


def adapter(name, model=None, state=None):
    if name == "claude":
        from .claude import Claude
        return Claude(model or "sonnet", state)
    return CLIS[name](model, state) if issubclass(CLIS[name], Headless) else CLIS[name](model)


def _stored(state):
    try:
        return json.loads((Path(state) / "providers.json").read_text())
    except FileNotFoundError:
        return {}


def load(state):
    """{name: settings} in registry order. A broken file raises: it must not silently authorize or forbid."""
    stored = _stored(state)
    return {name: {**base, **stored.get(name, {})} for name, base in DEFAULTS.items()}


def disabled(state):
    """Providers somebody turned off in this project, unlike those nobody turned on."""
    return {name for name, kept in _stored(state).items() if kept.get("authorized") is False}


def save(state, name, **settings):
    if name not in DEFAULTS:
        raise ValueError(f"unknown provider: {name}")
    if bad := sorted(set(settings) - set(SETTINGS)):
        raise ValueError(f"unknown setting: {bad}")
    from .egress import HOST
    if bad := [h for h in settings.get("hosts") or () if not HOST.fullmatch(h)]:
        raise ValueError(f"not host names: {', '.join(bad)}")
    stored = _stored(state)
    stored[name] = {**stored.get(name, {}), **settings}
    tmp = Path(state) / "providers.tmp"
    tmp.write_text(json.dumps(stored, indent=1))
    tmp.replace(Path(state) / "providers.json")
