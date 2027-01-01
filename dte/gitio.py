"""Git as the controller runs it: hooks, fsmonitor and user/system config never execute here,
because workers can write to some of those places."""
import os, shutil, subprocess
from pathlib import Path

ENV = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_COMMITTER_NAME": "dte",
       "GIT_COMMITTER_EMAIL": "dte@localhost", "GIT_TERMINAL_PROMPT": "0",
       "GIT_NO_REPLACE_OBJECTS": "1", "GIT_GRAFT_FILE": os.devnull, "GIT_ATTR_NOSYSTEM": "1"}


# which repository git works on comes from the folder, never from what the shell, or a hook that called dte, had exported
ELSEWHERE = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE", "GIT_PREFIX")


def inherited():
    return {k: v for k, v in os.environ.items() if k not in ELSEWHERE}


DURABLE = ("-c", "core.fsync=committed")         # objects and refs reach the disk before a record names them


def git(cwd, *args, check=True, env=(), wrap=None):
    argv = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false", *DURABLE, "-C", str(cwd), *args]
    if wrap:                                  # commands that walk a worker's files run confined as well
        argv = wrap(argv, [cwd])
    r = subprocess.run(argv, capture_output=True, text=True, env={**inherited(), **ENV, **dict(env)})
    if check and r.returncode:
        raise GitError(f"git {args[0]}: {r.stderr.strip()[:200]}")
    return r.stdout.strip() if check else r


def pinned(repo, tree):
    """Git environment for a worker's tree that ignores what `tree/.git` and `commondir` claim: the worker
    can rewrite both, and a config of its choosing would run commands as the controller."""
    common = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    admin = common / "worktrees" / Path(tree).name
    if not admin.is_dir():
        raise GitError(f"no worktree record for {Path(tree).name}")
    named = Path((admin / "gitdir").read_text().strip()).parent         # git renames the record when a name is taken
    if os.path.realpath(named) != os.path.realpath(tree):
        raise GitError(f"the worktree record {admin.name} belongs to {named}")
    return {"GIT_DIR": str(admin), "GIT_COMMON_DIR": str(common), "GIT_WORK_TREE": str(tree)}


def reset(repo, tree, sha, ignored=False):
    """Put a checkout back to exactly `sha` after untrusted commands ran in it, its `.git` file included: whatever
    they left there must not choose the configuration git runs with. `ignored`: also remove ignored files."""
    env, link = pinned(repo, tree), Path(tree) / ".git"
    text = f"gitdir: {env['GIT_DIR']}\n"
    if link.is_symlink() or not link.is_file() or link.read_bytes() != text.encode():
        if link.is_dir() and not link.is_symlink():
            shutil.rmtree(link)
        else:
            link.unlink(missing_ok=True)
        link.write_text(text)
    git(tree, "checkout", "-q", "--force", sha, env=env)
    git(tree, "clean", "-qfdx" if ignored else "-qfd", env=env)


def keep(repo, ref, sha):
    """Point `ref` at `sha`. A power cut can leave the ref an empty file, which git then refuses to update."""
    if git(repo, "rev-parse", "--verify", "-q", ref, check=False).stdout.strip() == sha:
        return
    loose = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")) / ref
    if loose.is_file() and not loose.is_symlink() and not loose.stat().st_size:
        loose.unlink()
    git(repo, "update-ref", ref, sha)


def drop_worktree(repo, path):
    """Remove without running git inside the directory."""
    shutil.rmtree(path, ignore_errors=True)
    git(repo, "worktree", "prune", check=False)


class GitError(Exception): pass
