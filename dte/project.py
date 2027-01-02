"""Which repository this is, and where its state lives. Nothing is assumed: `dte init` opts a repository in."""
import contextlib, hashlib, json, os, pwd, re
from dataclasses import dataclass
from pathlib import Path
from . import __version__
from .gitio import git, GitError
from .store import atomic


class ProjectError(Exception): pass


def base():
    """Where the state of every project of this computer is."""
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state").resolve() / "dte"


def _homes():
    """HOME and every folder above it; the account's HOME too, whatever $HOME says."""
    homes = {Path.home()}
    with contextlib.suppress(KeyError):
        homes.add(Path(pwd.getpwuid(os.getuid()).pw_dir))
    return [d for h in homes for d in (h.resolve(), *h.resolve().parents)]


def holds_home(path):
    """Is this folder the owner's HOME, or one above it? Such a repository is never a project: an agent's copy of it would hold the owner's life.
    Compared as files, so that another name of the same folder does not pass."""
    for d in _homes():
        with contextlib.suppress(OSError):
            if os.path.samefile(d, path):
                return True
    return False


def home_repository(top, common):
    """The folder of the repository that holds HOME, when the checkout `top`, whose Git data is in `common`, is that one or a part of it: a linked
    worktree holds the same files, and work in it, or in a submodule, is written into the same `.git`. Otherwise None."""
    if holds_home(top):
        return str(top)
    for d in _homes():
        data = d / ".git"
        with contextlib.suppress(OSError):
            if data.is_file():
                mark, _, where = data.read_text(errors="replace").partition("gitdir:")
                if mark or not where.strip():
                    continue                               # broken: git finds no repository there either
                data = d / where.strip()
            if (shared := data / "commondir").is_file():     # HOME is itself a linked worktree: what it shares counts
                data /= shared.read_text(errors="replace").strip()
            if data.exists() and Path(common).resolve().is_relative_to(data.resolve()):
                return str(d)
    return None


@dataclass(frozen=True)
class Project:
    repo: Path
    state: Path
    id: str

    @property
    def session(self):
        return f"dte-{self.id}"

    @staticmethod
    def locate(start, ending=False):
        """`ending`: only to stop, or take back, what an earlier version began where no project may be."""
        try:
            repo = Path(git(start, "rev-parse", "--show-toplevel")).resolve()
            common = git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
        except (GitError, FileNotFoundError):
            raise ProjectError(f"{start} is not a git repository") from None
        slug = re.sub(r"[^a-z0-9]+", "-", repo.name.lower()).strip("-")[:20] or "repo"
        pid = f"{slug}-{hashlib.sha256(str(repo).encode()).hexdigest()[:8]}"
        if not ending and (owner := home_repository(repo, common)):
            old = " An earlier version registered it: `dte stop` and `dte trust --revoke` still work here." if (base() / pid / "project.json").exists() else ""
            raise ProjectError(f"{repo}: the Git repository of {owner} is or contains your HOME: it is never a DTE project. "
                               f"Start one in a folder of its own: in it, `dte new .`{old}")
        return Project(repo, base() / pid, pid)

    def roots(self):
        return sorted(git(self.repo, "rev-list", "--max-parents=0", "HEAD").split())

    @classmethod
    def init(cls, start):
        p = cls.locate(start)
        try:
            roots = p.roots()
        except GitError:
            raise ProjectError("the repository has no commit yet") from None
        p.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        marker = p.state / "project.json"
        if marker.exists():
            return cls.open(start)
        marker.write_text(json.dumps({"repo": str(p.repo), "roots": roots, "version": __version__}))
        return p

    def version(self):
        """The version this project was begun with, or last shown to its owner by; "" before 3.1.0rc3, which did not say."""
        said = json.loads((self.state / "project.json").read_text()).get("version")
        return said if isinstance(said, str) else ""

    def seen(self):
        """The owner was told what changed since the version this project comes from."""
        marker = self.state / "project.json"
        atomic(marker, {**json.loads(marker.read_text()), "version": __version__})

    @classmethod
    def open(cls, start, ending=False):
        p = cls.locate(start, ending)
        try:
            known = json.loads((p.state / "project.json").read_text())
        except FileNotFoundError:
            raise ProjectError(f"{p.repo} is not a DTE project: run `dte init` there") from None
        if known["repo"] != str(p.repo) or not set(known["roots"]) & set(p.roots()):
            raise ProjectError(f"{p.repo} now holds a different repository than the one initialised")
        return p
