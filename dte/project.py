"""Which repository this is, and where its state lives. Nothing is assumed: `dte init` opts a repository in."""
import hashlib, json, os, re
from dataclasses import dataclass
from pathlib import Path
from .gitio import git, GitError


class ProjectError(Exception): pass


def base():
    """Where the state of every project of this computer is."""
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state").resolve() / "dte"


@dataclass(frozen=True)
class Project:
    repo: Path
    state: Path
    id: str

    @property
    def session(self):
        return f"dte-{self.id}"

    @staticmethod
    def locate(start):
        try:
            repo = Path(git(start, "rev-parse", "--show-toplevel")).resolve()
        except (GitError, FileNotFoundError):
            raise ProjectError(f"{start} is not a git repository") from None
        slug = re.sub(r"[^a-z0-9]+", "-", repo.name.lower()).strip("-")[:20] or "repo"
        pid = f"{slug}-{hashlib.sha256(str(repo).encode()).hexdigest()[:8]}"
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
        marker.write_text(json.dumps({"repo": str(p.repo), "roots": roots}))
        return p

    @classmethod
    def open(cls, start):
        p = cls.locate(start)
        try:
            known = json.loads((p.state / "project.json").read_text())
        except FileNotFoundError:
            raise ProjectError(f"{p.repo} is not a DTE project: run `dte init` there") from None
        if known["repo"] != str(p.repo) or not set(known["roots"]) & set(p.roots()):
            raise ProjectError(f"{p.repo} now holds a different repository than the one initialised")
        return p
