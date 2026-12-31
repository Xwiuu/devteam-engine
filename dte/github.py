"""GitHub through `gh` and Git, run by the controller side only: workers have neither network nor these credentials.
READ and WRITE operations are kept apart; a failure to reach the service is never read as an answer."""
import json, os, subprocess

from .gitio import GitError


class Unavailable(Exception):
    pass


def _gh(repo, *args):
    try:
        done = subprocess.run([os.environ.get("DTE_GH_BIN", "gh"), *args], cwd=repo, capture_output=True, text=True,
                              timeout=60, env={**os.environ, "GH_PROMPT_DISABLED": "1", "NO_COLOR": "1"})
    except (OSError, subprocess.TimeoutExpired) as e:
        raise Unavailable(str(e)[:200])
    if done.returncode:
        raise Unavailable(done.stderr.strip()[:200] or f"gh exited {done.returncode}")
    return done.stdout


def _json(repo, *args):
    try:
        return json.loads(_gh(repo, *args))
    except ValueError:
        raise Unavailable("gh did not answer in JSON")


# ---- read
def repository(repo):
    found = _json(repo, "repo", "view", "--json", "nameWithOwner,defaultBranchRef")
    return found["nameWithOwner"], found["defaultBranchRef"]["name"]


def issues(repo):
    return _json(repo, "issue", "list", "--state", "open", "--limit", "100", "--json", "number,title,labels,state")


def issue(repo, number):
    return _json(repo, "issue", "view", str(int(number)), "--json", "number,title,body,labels,state,url")


def pull_requests(repo, branch):
    return _json(repo, "pr", "list", "--head", branch, "--state", "all", "--json",
                 "number,url,state,headRefName,headRefOid,baseRefName,mergeCommit")


def check_runs(repo, name, sha):
    return _json(repo, "api", f"repos/{name}/commits/{sha}/check-runs?per_page=100")


def statuses(repo, name, sha):
    """The older commit statuses, which external CI services still use: latest one per context."""
    return _json(repo, "api", f"repos/{name}/commits/{sha}/status?per_page=100")


def annotations(repo, name, run):
    return _json(repo, "api", f"repos/{name}/check-runs/{int(run)}/annotations")


def releases(repo):
    return _json(repo, "release", "list", "--limit", "20", "--json", "tagName,isDraft,publishedAt")


def has_release(repo, tag):
    try:
        _gh(repo, "release", "view", tag, "--json", "tagName")
        return True
    except Unavailable as e:
        if "not found" in str(e).lower():
            return False
        raise


def remote_sha(repo, remote, ref):
    """What the remote really holds; "" when the ref does not exist."""
    out = _git(repo, "ls-remote", remote, ref)
    return next((line.split("\t")[0] for line in out.splitlines() if line.split("\t")[1] == ref), "")


# ---- write (each one only after release.require)
def push(repo, remote, sha, ref):
    """Exactly this commit to this ref. Never forced: a remote that moved refuses."""
    _git(repo, "push", "--no-verify", remote, f"{sha}:{ref}")


def create_pull_request(repo, head, base, title, body_file):
    _gh(repo, "pr", "create", "--head", head, "--base", base, "--title", title, "--body-file", str(body_file))


def edit_pull_request(repo, number, body_file):
    _gh(repo, "pr", "edit", str(int(number)), "--body-file", str(body_file))


def merge_pull_request(repo, number, sha):
    _gh(repo, "pr", "merge", str(int(number)), "--merge", "--match-head-commit", sha)


def create_release(repo, tag, notes_file):
    _gh(repo, "release", "create", tag, "--verify-tag", "--title", tag, "--notes-file", str(notes_file))


def _git(repo, *args):
    """With the owner's Git configuration (it holds the credential helper), and without any hook."""
    done = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-C", str(repo), *args], capture_output=True,
                          text=True, timeout=300, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if done.returncode:
        raise GitError(f"git {args[0]}: {done.stderr.strip()[-300:]}")
    return done.stdout
