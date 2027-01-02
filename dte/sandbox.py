"""Strict isolation with bubblewrap: an empty root with the system, the tool directories, and only what one unit
needs. Which unit it is follows from what it may write:

  agent   a worker (tree + outbox), a reviewer (review directory), a permanent pane (nothing): network, its own CLI
          home under state/agent-home, and the DTE credential if the owner provided one
  check   anything else (acceptance, git over a worker's files): no network, no credential

A worker's git is a private copy of `.git` mounted over the real one, with its own object store: it cannot touch
other branches, hooks or config. `collect` brings in only the task's branch, after refusing anything planted there.
Not covered (docs/dte-s09): kernel escapes, the network of agents, and what a credential given to an agent can do."""
import functools, json, os, re, shutil, subprocess, tempfile
from pathlib import Path
from . import prices, profiles, providers
from .gitio import git, DURABLE, ENV
from .store import read_regular

PACKAGE = Path(__file__).resolve().parents[1]
TOOLS = (".local/bin", ".local/lib", ".local/share/claude", ".nvm", ".cargo/bin", ".rustup", ".kimi-code/bin", ".opencode/bin")
# packages already downloaded for a toolchain: libraries only, the files with a registry's password are beside them and stay out
# and each is shown only to a project whose own commands name the tool: what another project downloaded may be private
CACHES = {r"\bmvnw?\b": (".m2/repository", ".m2/wrapper"), r"\bcargo\b": (".cargo/registry",), r"\bgo (test|build|vet|run)\b": ("go/pkg/mod",),
          r"\b(dart|flutter)\b": (".pub-cache/hosted", ".pub-cache/hosted-hashes"), r"\bgradlew?\b": (".gradle/wrapper",)}
GRADLE = "/dte-gradle"                      # where Gradle is told to look for them (detect.py)


@functools.cache
def layered():
    """Can this bubblewrap put a layer over a folder that is thrown away afterwards (0.11, and a kernel that allows it)?"""
    try:
        return subprocess.run(["bwrap", "--ro-bind", "/", "/", "--overlay-src", "/usr/share", "--tmp-overlay", "/usr/share", "true"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def seen(source, place):
    """Shown as it is; what is written there is thrown away, or refused where no layer can be made."""
    return ["--overlay-src", source, "--tmp-overlay", place] if layered() else ["--ro-bind", source, place]


AUTONOMY = ("--permission-mode=dontAsk", "--allowedTools=Bash,Read,Edit,Write,Glob,Grep,NotebookEdit,Skill",
            "--disallowedTools=WebFetch,WebSearch")


class Rejected(RuntimeError): pass


# Codex may run commands, and they must not read the login it uses: its own inner sandbox hides that directory from them
CODEX_CONFIG = '''# written by DTE before each start
approval_policy = "never"
default_permissions = "dte"
cli_auth_credentials_store = "file"
forced_login_method = "chatgpt"
check_for_update_on_startup = false

[permissions.dte.filesystem]
":root" = "write"
{home} = "deny"

[analytics]
enabled = false
'''


# our sandbox is the boundary, so nothing asks inside it; nothing of the repository may add plugins, and nothing is shared or uploaded
ALLOWED = json.dumps({"permission": {"*": "allow", "external_directory": "allow", "webfetch": "deny", "websearch": "deny", "question": "deny"},
                      "share": "disabled", "autoupdate": False})
OPENCODE = {"OPENCODE_CONFIG_CONTENT": ALLOWED, "OPENCODE_DISABLE_PROJECT_CONFIG": "1", "OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_PURE": "1"}
KILO = {"KILO_CONFIG_CONTENT": ALLOWED, "KILO_DISABLE_PROJECT_CONFIG": "1", "KILO_DISABLE_AUTOUPDATE": "1", "KILO_PURE": "1", "KILO_ACCOUNT_BACKEND": "file",
        "KILO_SESSION_RETRY_LIMIT": "5", "KILO_DISABLE_SESSION_INGEST": "1", "KILO_DISABLE_SHARE": "1", "KILO_TELEMETRY_LEVEL": "off", "KILO_NO_DAEMON": "1"}


def own_home(name, directory, home):
    """Environment that keeps one provider's CLI inside `directory`, and where its login files are seen: {variable: value}, root."""
    if name == "codex":
        return {"CODEX_HOME": directory}, directory.parent          # account is ".codex/auth.json": see _provider
    if name == "kimi":
        return {"KIMI_CODE_HOME": directory / ".kimi-code", "KIMI_CODE_TRUST_WORKSPACE": "1", "KIMI_DISABLE_TELEMETRY": "1", "KIMI_CODE_NO_AUTO_UPDATE": "1"}, directory
    if name in ("opencode", "kilo"):
        return {"XDG_DATA_HOME": directory / ".local/share", "XDG_CONFIG_HOME": directory / ".config", "XDG_STATE_HOME": directory / ".local/state",
                "XDG_CACHE_HOME": directory / ".cache", **(OPENCODE if name == "opencode" else KILO)}, directory
    return {"AGY_CLI_DISABLE_AUTO_UPDATE": "true"}, directory       # Antigravity knows only HOME/.gemini


# The CLI compacts some 33 000 tokens before the window it is given (seen at 67 000 to 81 000 of 100 000, docs/bench/06). With this
# much more it still compacts below the dearer range, and the conversations that end near 70 000 are not compacted at all.
COMPACT_SLACK = 15_000


def limits_available():
    return bool(shutil.which("systemd-run")) and subprocess.run(
        ["systemd-run", "--user", "--scope", "-q", "--", "true"], capture_output=True, timeout=30).returncode == 0


class Sandbox:
    confines_roles = True

    def __init__(self, project, policy):
        self.p, self.policy = project, policy
        self.common = Path(git(project.repo, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()

    @property
    def autonomous(self):
        """Inside a closed sandbox of a trusted repository the boundary is the authorisation: no prompt per command."""
        return bool(self.policy["trusted"] and not self.policy["agent_network"])

    def private(self, tid):
        return self.p.state / "gitdirs" / tid

    def objects(self, tid):
        return self.p.state / "objects" / tid

    def prepare(self, tid):
        """(Re)write the worker's copy of `.git` from the real one, before each launch. Its new objects stay."""
        private, store = self.private(tid), self.objects(tid)
        shutil.rmtree(private, ignore_errors=True)
        for d in (private / "refs", private / "hooks", private / "info", private / "objects", private / "logs",
                  private / "worktrees" / tid, store):
            d.mkdir(parents=True, exist_ok=True)
        for name in ("HEAD", "config", "packed-refs", "info/exclude", "info/attributes", "shallow"):
            if (self.common / name).is_file():
                shutil.copyfile(self.common / name, private / name)
        shutil.copytree(self.common / "refs", private / "refs", dirs_exist_ok=True)
        (private / "refs/heads/dte").mkdir(parents=True, exist_ok=True)
        self._seen(tid).write_text(self.tip(tid))
        self._alternates(tid)

    def _seen(self, tid):
        """The task branch as last exchanged with the worker: outside its copy, where it cannot write."""
        return self.p.state / "gitdirs" / f"{tid}.tip"

    def discard(self, tid):
        """After integration: every object that matters is in the repository."""
        shutil.rmtree(self.private(tid), ignore_errors=True)
        shutil.rmtree(self.objects(tid), ignore_errors=True)
        self._seen(tid).unlink(missing_ok=True)

    def _alternates(self, tid):
        """Point the private store at the real one (seen inside as /dte-objects); refuse planted links."""
        store = self.objects(tid)
        for found in [store, *store.rglob("*")]:
            if not os.path.lexists(found):          # git's own background maintenance removes its lock while this looks
                continue
            if found.is_symlink() or not (found.is_dir() or found.is_file()):
                raise Rejected(f"object store of {tid} holds a link or special file: {found.name}")
        shutil.rmtree(store / "info", ignore_errors=True)
        opened, only = [], os.O_NOFOLLOW | os.O_CLOEXEC           # never through a link put there since the look above
        try:
            opened.append(os.open(store, os.O_RDONLY | os.O_DIRECTORY | only))
            os.mkdir("info", dir_fd=opened[-1])
            opened.append(os.open("info", os.O_RDONLY | os.O_DIRECTORY | only, dir_fd=opened[-1]))
            opened.append(os.open("alternates", os.O_WRONLY | os.O_CREAT | os.O_EXCL | only, 0o644, dir_fd=opened[-1]))
            os.write(opened[-1], b"/dte-objects\n")
        except OSError as e:
            raise Rejected(f"object store of {tid} changed while it was prepared: {e.strerror}") from None
        finally:
            for fd in opened:
                os.close(fd)

    def tip(self, tid):
        """The task branch as the worker left it, read as text: git is never run on the worker's `.git`."""
        private, name = self.private(tid), f"refs/heads/dte/{tid}"
        raw = read_regular(private / name, 200)
        if raw is None:
            packed = read_regular(private / "packed-refs") or b""
            raw = next((line.split()[0] for line in packed.splitlines() if line.endswith(b" " + name.encode())), b"")
        sha = raw.decode(errors="replace").strip()
        return sha if len(sha) == 40 and all(c in "0123456789abcdef" for c in sha) else ""

    def bring(self, tid, commit):
        """Copy the objects of `commit` from the worker's store. git recomputes every id while unpacking."""
        if subprocess.run(["git", "-C", str(self.p.repo), "cat-file", "-e", f"{commit}^{{commit}}"],
                          capture_output=True).returncode == 0:
            return
        self._alternates(tid)
        (self.objects(tid) / "info/alternates").unlink()                # only this store and the repository's
        env = {**os.environ, **ENV, "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(self.objects(tid))}
        base = ["git", "-C", str(self.p.repo), "-c", "core.hooksPath=/dev/null", *DURABLE]
        have = git(self.p.repo, "for-each-ref", "--format=^%(objectname)").splitlines()
        wanted = "\n".join([commit, *have]) + "\n"
        try:
            with tempfile.TemporaryFile() as pack:
                made = subprocess.run([*base, "pack-objects", "-q", "--revs", "--stdout"], env=env, stdout=pack,
                                      stderr=subprocess.PIPE, input=wanted.encode(), timeout=120)
                pack.seek(0)
                if made.returncode:
                    raise Rejected(f"objects of {tid} cannot be imported: {made.stderr.decode(errors='replace')[-200:]}")
                done = subprocess.run([*base, "unpack-objects", "-q"], stdin=pack, env={**os.environ, **ENV},
                                      capture_output=True, timeout=120)
                if done.returncode:
                    raise Rejected(f"objects of {tid} are damaged: {done.stderr.decode(errors='replace')[-200:]}")
        finally:
            self._alternates(tid)

    def collect(self, tid):
        """Move the real task branch to where the worker left its own."""
        if not self.private(tid).is_dir():
            return
        self._alternates(tid)
        ref = f"refs/heads/dte/{tid}"
        sha, seen = self.tip(tid), self._seen(tid)
        if not sha or (seen.is_file() and seen.read_text() == sha):
            return                              # the worker did not move it: whatever the branch is now, stays
        if sha != git(self.p.repo, "rev-parse", "--verify", "-q", ref, check=False).stdout.strip():
            self.bring(tid, sha)
            git(self.p.repo, "update-ref", ref, sha)
        seen.write_text(sha)

    def _first_run(self, home):
        """Answer, in DTE's private config only, the two startup dialogs of a fresh Claude home: the theme tour and
        trust of the one repository the owner ran `dte trust` on. Every other dialog stays for a person."""
        try:
            fd = os.open(home / ".claude.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            return
        with os.fdopen(fd, "w") as f:
            json.dump({"hasCompletedOnboarding": True,
                       "projects": {str(self.p.repo): {"hasTrustDialogAccepted": True}}}, f)

    def __call__(self, argv, writable):
        writable = [Path(w).resolve() for w in writable]
        state, home = self.p.state, Path.home().resolve()
        under = lambda area: next((w.relative_to(state / area).parts[0] for w in writable
                                   if w.is_relative_to(state / area)), None)
        tid, review, planning = under("worktrees"), under("reviews"), under("missions")
        agent = not writable or bool(review) or bool(planning) or under("outbox") is not None
        cli, claude = None, os.path.basename(os.environ.get("DTE_CLAUDE_BIN", "claude"))
        args = ["bwrap", "--die-with-parent", "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try",
                "--ro-bind", "/usr", "/usr", "--ro-bind", "/etc", "/etc", "--proc", "/proc", "--dev", "/dev"]
        for name in ("bin", "sbin", "lib", "lib64"):
            if os.path.islink(f"/{name}"):
                args += ["--symlink", os.readlink(f"/{name}"), f"/{name}"]
        for name in ("/tmp", "/run", "/var", home):
            args += ["--tmpfs", name]
        if self.policy["agent_network"] if agent else self.policy["check_network"]:
            args += ["--ro-bind-try", "/run/systemd/resolve", "/run/systemd/resolve"]   # DNS goes with the network
        else:
            args += ["--unshare-net"]
        reads = [home / t for t in TOOLS] + [Path(p) for p in self.policy["read"]] + [PACKAGE / "dte"]
        for path in reads:
            args += ["--ro-bind-try", path, path]
        args += self._toolchain(home)
        if tid:                                             # a worker, or git run over its files
            if not self.private(tid).is_dir():
                self.prepare(tid)
            admin = self.common / "worktrees" / tid
            args += ["--ro-bind", self.common / "objects", "/dte-objects", "--bind", self.private(tid), self.common,
                     "--bind", self.objects(tid), self.common / "objects", "--bind", admin, admin]
            for name in ("commondir", "gitdir"):
                if (admin / name).is_file():
                    args += ["--ro-bind", admin / name, admin / name]
        else:
            if planning:                                    # committed files only, at the repository's own path
                args += ["--ro-bind", state / "missions" / planning / "tree", self.p.repo]
            args += ["--ro-bind", self.common, self.common]
        if under("verify"):                                 # the frozen criteria, for checks only
            args += ["--ro-bind-try", state / "criteria", state / "criteria"]
        for path in self.policy["write"]:
            args += ["--bind-try", path, path]
        for path in writable:
            args += ["--bind", path, path]
        for path in writable:
            if path.parent in (state / "worktrees", state / "verify") and path.is_dir():
                args += self._installed(path)
        if agent:
            own = state / "agent-home" / (tid or review or ("missions" if planning else "roles"))
            cli = os.path.basename(str(argv[0]))        # a credential goes only to the CLI it was made for
            provider = providers.provider_of(argv)
            if provider in ("claude", ""):                  # one provider's home is never there for another to plant something in
                directory = own / "claude"
                directory.mkdir(parents=True, exist_ok=True)
                args += ["--bind", directory, directory, "--setenv", "CLAUDE_CONFIG_DIR", directory]
            else:
                args += self._provider(provider, own / provider, home)
            model = next((b for a, b in zip(argv, argv[1:]) if a == "--model"), "")
            if cli == claude and (limit := prices.long_prompt(model)):          # compact before the dearer range
                args += ["--setenv", "CLAUDE_CODE_AUTO_COMPACT_WINDOW", limit + COMPACT_SLACK, "--setenv", "CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", 90]
            if cli == claude:           # sessions are short and never pause for long: the hour of cache costs 60% more to write
                args += ["--setenv", "CLAUDE_CODE_PROMPT_CACHE_TTL", "5m", "--setenv", "CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL", "5m"]
            if cli == claude and self.policy["trusted"]:
                self._first_run(own / "claude")
            if cli == claude and (api := state / "net/api.sock").exists():
                args += ["--ro-bind", api.parent, api.parent, "--setenv", "DTE_API_SOCKET", api]
        if agent and cli == claude and self.autonomous:
            argv = [argv[0], *AUTONOMY, *argv[1:]]
        args += ["--", "/usr/bin/python3", "-I", PACKAGE / "dte/scrub.py", *argv]
        # before the sandbox too: whoever is inside can read the environment bubblewrap itself was started with
        args = ["/usr/bin/python3", "-I", PACKAGE / "dte/scrub.py", "--outside", *args]
        limits = [f"{key}={value}" for key, value in (("MemoryMax", self._mib("memory_max_mib")),
                                                       ("TasksMax", self.policy["tasks_max"])) if value]
        if limits:
            swap = ["-p", "MemorySwapMax=0"] if self.policy["memory_max_mib"] else []
            args = ["systemd-run", "--user", "--scope", "-q", "--collect", *[x for l in limits for x in ("-p", l)],
                    *swap, "--", *args]
        return [str(a) for a in args]

    def _toolchain(self, home):
        """What the project's own tools need from HOME: downloaded packages and, when a tool lives there, its folder."""
        profile = profiles.load(self.p.state) or {}
        runs = "\n".join([profile.get("test", ""), *(c["run"] for c in profile.get("checks", ()))])
        args = [x for tool, kept in CACHES.items() if re.search(tool, runs) for c in kept if (home / c).is_dir() for x in seen(home / c, home / c)]
        if re.search(r"\bgradlew?\b", runs) and (home / ".gradle/caches").is_dir():
            args += ["--ro-bind", home / ".gradle/caches", GRADLE]
        for tool in profile.get("tools", ()):
            if not (found := shutil.which(tool)):
                continue
            for path in {Path(found).absolute().parent, Path(found).resolve().parent}:
                root = path.parent if path.name == "bin" else path
                # a folder of its own, never HOME, a hidden one that may hold anything, or the state of DTE
                if root.is_relative_to(home) and root != home and not any(r == root or root.is_relative_to(r) for r in (home / t for t in TOOLS)) \
                        and root.parent != home / ".local" and root != home / ".local" and not (root / ".git").is_file():
                    args += seen(root, root)
        return args

    def _installed(self, tree):
        """The packages installed beside the owner's code and ignored by Git: they are in no commit, and nothing can be downloaded here."""
        args = []
        for name in (profiles.load(self.p.state) or {}).get("uses", ()):
            source, place = self.p.repo / name, tree / name
            if not source.is_dir() or source.is_symlink() or not source.resolve().is_relative_to(self.p.repo) or not place.parent.is_dir() \
                    or place.parent.resolve() != place.parent or place.is_symlink() or not self._ignored(name):
                continue
            args += seen(source, place)
        return args

    def _ignored(self, name):
        return subprocess.run(["git", "-C", str(self.p.repo), "-c", "core.fsmonitor=false", "check-ignore", "-q", f"{name}/x"], capture_output=True, timeout=20).returncode == 0

    def installed(self):
        """When the packages last changed: a kept result of the tests is not one of other packages."""
        return [f"{n}:{(self.p.repo / n).stat().st_mtime_ns}" for n in (profiles.load(self.p.state) or {}).get("uses", ()) if (self.p.repo / n).is_dir()]

    def _provider(self, name, directory, home):
        """What one provider's CLI gets: a home of this unit, its login read-only, and the way out to its own addresses."""
        records = directory / providers.RECORDS
        records.mkdir(parents=True, exist_ok=True)
        given, root = own_home(name, directory, home)
        given["DTE_SESSION_DIR"] = records
        args = ["--bind", directory, directory]
        if name == "codex":
            self._write(directory / "config.toml", CODEX_CONFIG.format(home=json.dumps(str(directory))))
        if name == "agy":
            # beside the agent's directory, never in it: a link left there would be followed out here, to anywhere
            kept = directory.with_name("agy-gemini")
            kept.mkdir(exist_ok=True)
            args += ["--bind", kept, home / ".gemini"]
            root = home
        way = self.p.state / f"net-{name}/egress.sock"
        if way.exists():
            args += ["--ro-bind", way.parent, way.parent, "--setenv", "DTE_EGRESS_SOCKET", way]
        if way.exists() or self.policy["agent_network"]:        # a login is shown only where it can be of use
            for inside, file in providers.login(self.p.state, name).items():
                args += ["--ro-bind", file, directory / "auth.json" if name == "codex" else root / inside]
        for var, value in given.items():
            args += ["--setenv", var, value]
        return [*args, "--setenv", "DTE_GIVEN", ",".join(given)]

    @staticmethod
    def _write(path, text):
        """In a directory the agent can write: replaced, never written through a link it left there."""
        fresh = path.with_name(path.name + ".dte")
        for old in (fresh, path):
            if old.is_dir() and not old.is_symlink():
                raise Rejected(f"{path.name} became a directory")
            old.unlink(missing_ok=True)
        fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(fresh, path)

    def _mib(self, key):
        return f"{self.policy[key]}M" if self.policy[key] else 0
