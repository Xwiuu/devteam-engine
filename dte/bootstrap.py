"""From a folder to a project DTE can work on: a repository, a first commit, a test command. Nothing here claims that anything
works: a project without tests is recorded as such, and its first mission has to bring them (mission.py, FOUNDATION)."""
import json, os, re, subprocess
from pathlib import Path

from . import detect, profiles, quality
from .gitio import git, inherited, GitError
from .project import holds_home, home_repository

# never taken into a first commit without the owner naming them one by one
PRIVATE = re.compile(r"(^|/)(\.env(\..+)?|.*\.(pem|key|p12|pfx|kdbx)|id_(rsa|dsa|ecdsa|ed25519)|credentials(\.json)?|\.netrc|\.npmrc|\.pypirc)$", re.I)
SHOWN, LARGEST = 12, 5 << 20


class Refused(ValueError): pass


def _git(path, *args):
    """As the owner, with their identity, but no hook of theirs and no prompt."""
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "commit.gpgsign=false", "-C", str(path), *args], capture_output=True, text=True,
                          env={**inherited(), "GIT_TERMINAL_PROMPT": "0"})


def look(path):
    """What is there: {"repository", "root", "commits", "loose": files nobody committed, "outer"}. A repository that
    holds the owner's HOME is not this folder's: it is named in "outer" and left alone."""
    path = Path(path)
    top = _git(path, "rev-parse", "--show-toplevel") if path.is_dir() else None
    if not top or top.returncode:
        return {"repository": False, "root": str(path), "commits": False, "loose": []}
    root = top.stdout.strip()
    if outer := home_repository(root, _git(path, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()):
        return {"repository": False, "root": str(path.resolve()), "commits": False, "loose": [], "outer": outer}
    commits = _git(root, "rev-parse", "-q", "--verify", "HEAD").returncode == 0
    # names only: `git status` would run the filters this folder's own configuration names, and nobody trusted it yet
    listed = "" if commits else _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").stdout
    return {"repository": True, "root": root, "commits": commits, "loose": sorted({x for x in listed.split("\0") if x})}


def unsafe(root, names):
    """Files that must not enter a commit made on somebody's behalf, with the reason."""
    out = []
    for name in names:
        path = Path(root) / name
        if PRIVATE.search(name):
            out.append(f"{name}: may hold a credential")
        elif path.is_symlink() or not path.is_file():
            continue
        elif path.stat().st_size > LARGEST:
            out.append(f"{name}: {path.stat().st_size >> 20} MiB")
        elif quality.SECRETS.search(path.read_text(errors="ignore")):
            out.append(f"{name}: holds something that looks like a credential")
    return out


def create(path):
    """A new folder (or an empty one) with a repository in it."""
    path = Path(os.path.expanduser(str(path))).absolute()
    if holds_home(path):
        raise Refused(f"{path} is or contains HOME: choose a folder of its own")
    if ".git" in path.resolve().parts or home_repository(path, path):
        raise Refused(f"{path} is inside the data of a Git repository: choose another folder")
    if look(path).get("outer") and (path / ".git").exists():             # a linked worktree or a submodule: `git init` would write into HOME's own
        raise Refused(f"{path} is part of the repository that holds your HOME: choose another folder")
    if path.exists() and not path.is_dir():
        raise Refused(f"{path} is a file")
    if (found := look(path))["repository"] and Path(found["root"]).resolve() != path.resolve():
        raise Refused(f"{path} is inside the repository {found['root']}: open that one, or choose another folder")
    path.mkdir(parents=True, exist_ok=True)
    if not found["repository"] and (r := _git(path, "init", "-q", "-b", "main")).returncode:
        raise Refused(f"git init: {r.stderr.strip()[:200]}")
    return path


def first_commit(root, language="", include=False):
    """The commit everything is compared with. In an empty repository it holds a .gitignore and nothing else; files that are already there
    are committed only when the owner said so, and never one that looks like a credential."""
    found = look(root)
    if not found["repository"]:
        raise Refused(f"{root} is not a git repository" + (f" of its own: that of {found['outer']} holds your HOME and is never used" if found.get("outer") else ""))
    root = Path(found["root"])
    if found["commits"]:
        return False
    loose = found["loose"]
    if loose and not include:
        raise Refused(f"{len(loose)} file(s) here were never committed ({', '.join(loose[:SHOWN])}{', ...' if len(loose) > SHOWN else ''}): "
                      "commit them yourself, or `dte setup commit --include-files`")
    if bad := unsafe(root, loose):
        raise Refused(f"not committed for you: {'; '.join(bad[:SHOWN])}. List them in .gitignore or move them, then try again")
    if not (ignore := root / ".gitignore").exists():
        ignore.write_text(profiles.IGNORE.get(language, "") or "# files that are never committed\n")
    who = [] if _git(root, "config", "user.email").stdout.strip() and _git(root, "config", "user.name").stdout.strip() else \
        ["-c", "user.name=dte", "-c", "user.email=dte@localhost"]
    for args in (["add", "-A"], [*who, "commit", "-q", "-m", "Start of the project"]):
        if (r := _git(root, *args)).returncode:
            raise Refused(f"git {args[-1] if args[0] == 'add' else 'commit'}: {(r.stderr or r.stdout).strip()[:300]}")
    return True


def found(repo):
    """What the committed files say of how this project is built and tested (detect.py)."""
    try:
        return detect.look(repo, git(repo, "ls-files").split("\n"))
    except GitError:
        return detect.look(repo, [])


def custom(name, test, tests):
    """A profile in the owner's own words, for a toolchain that is not built in."""
    if "$DTE_REPORT" not in test and "${DTE_REPORT}" not in test:
        raise Refused("the test command must write a JUnit XML report to \"$DTE_REPORT\": without one, nobody can tell tests that passed from no tests at all")
    if not tests:
        raise Refused("say which files are tests, as globs such as `spec/*.rb`: they are protected and run first without the change")
    return {"name": re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "custom", "test": test, "tests": tests, "checks": []}


def describe(profile):
    return json.dumps({k: profile[k] for k in ("name", "test", "tests") if k in profile})
