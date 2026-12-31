"""Strict isolation with bubblewrap: an empty root with the system, the tool directories, and only what one unit
needs. Which unit it is follows from what it may write:

  agent   a worker (tree + outbox), a reviewer (review directory), a permanent pane (nothing): network, its own CLI
          home under state/agent-home, and the DTE credential if the owner provided one
  check   anything else (acceptance, git over a worker's files): no network, no credential

A worker's git is a private copy of `.git` mounted over the real one, with its own object store: it cannot touch
other branches, hooks or config. `collect` brings in only the task's branch, after refusing anything planted there.
Not covered (docs/dte-s09): kernel escapes, the network of agents, and what a credential given to an agent can do."""
import json, os, shutil, subprocess, tempfile
from pathlib import Path
from . import prices
from .gitio import git, DURABLE, ENV
from .store import read_regular

PACKAGE = Path(__file__).resolve().parents[1]
TOOLS = (".local/bin", ".local/lib", ".local/share/claude", ".nvm", ".cargo/bin", ".rustup")


AUTONOMY = ("--permission-mode=dontAsk", "--allowedTools=Bash,Read,Edit,Write,Glob,Grep,NotebookEdit,Skill",
            "--disallowedTools=WebFetch,WebSearch")


class Rejected(RuntimeError): pass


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
        if agent:
            own = state / "agent-home" / (tid or review or ("missions" if planning else "roles"))
            cli = os.path.basename(str(argv[0]))        # a credential goes only to the CLI it was made for
            for var, name in (("CLAUDE_CONFIG_DIR", "claude"), ("CODEX_HOME", "codex")):
                directory = own / name
                if name == "codex" and cli == "codex" and self.policy["agent_network"] and (state / "auth/codex").is_dir():
                    directory = state / "auth/codex"        # the owner's login made for DTE, shared by its agents
                directory.mkdir(parents=True, exist_ok=True)
                args += ["--bind", directory, directory, "--setenv", var, directory]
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
        limits = [f"{key}={value}" for key, value in (("MemoryMax", self._mib("memory_max_mib")),
                                                       ("TasksMax", self.policy["tasks_max"])) if value]
        if limits:
            swap = ["-p", "MemorySwapMax=0"] if self.policy["memory_max_mib"] else []
            args = ["systemd-run", "--user", "--scope", "-q", "--collect", *[x for l in limits for x in ("-p", l)],
                    *swap, "--", *args]
        return [str(a) for a in args]

    def _mib(self, key):
        return f"{self.policy[key]}M" if self.policy[key] else 0
