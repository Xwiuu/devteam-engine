"""Per-task checkpoints: what was known at each transition. A checkpoint is never the truth; git, the ledger and
the processes are. One file per sequence number, written atomically and carrying its own digest."""
import hashlib, json, os
from pathlib import Path
from .gitio import git


def _digest(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


class Checkpoints:
    def __init__(self, state, project):
        self.root, self.project = Path(state) / "checkpoints", project

    def _files(self, tid):
        return sorted((self.root / tid).glob("[0-9]*.json"), reverse=True)

    def latest(self, tid):
        """(newest valid checkpoint or None, names of newer files that were ignored)."""
        ignored = []
        for path in self._files(tid):
            try:
                record = json.loads(path.read_text())
                body = record["body"]
                if record["digest"] == _digest(body) and record["project"] == self.project:
                    return body, ignored
            except (ValueError, KeyError, TypeError):
                pass
            ignored.append(path.name)
        return None, ignored

    def write(self, tid, body):
        if self.latest(tid)[0] == body:
            return
        directory = self.root / tid
        directory.mkdir(parents=True, exist_ok=True)
        files = self._files(tid)
        number = int(files[0].stem) + 1 if files else 1
        tmp = directory / f"{number:06}.tmp"
        with open(tmp, "w") as f:
            json.dump({"project": self.project, "body": body, "digest": _digest(body)}, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, directory / f"{number:06}.json")


def in_head(repo, sha):
    return bool(sha) and git(repo, "merge-base", "--is-ancestor", sha, "HEAD", check=False).returncode == 0


def integrated(body, repo):
    """The checkpoint says this task was merged and the merge really is there."""
    return body.get("delivery_state") == "INTEGRATED" and in_head(repo, body.get("candidate"))


def reconcile(body, repo, task_state, branch_tip, workers_alive):
    """Differences between a checkpoint and reality, for people and for the next execution."""
    issues = []
    if body.get("task_state") != task_state:
        issues.append(f"checkpoint task state {body.get('task_state')}, ledger says {task_state}")
    if body.get("branch_tip") and branch_tip and body["branch_tip"] != branch_tip:
        issues.append(f"task branch moved since the checkpoint: {body['branch_tip'][:12]} -> {branch_tip[:12]}")
    if body.get("workers_alive") is not None and body["workers_alive"] != workers_alive:
        issues.append(f"checkpoint saw {body['workers_alive']} worker process(es), there are {workers_alive}")
    if body.get("delivery_state") == "INTEGRATED" and not in_head(repo, body.get("candidate")):
        issues.append(f"integrated candidate {str(body.get('candidate'))[:12]} is not in HEAD")
    return issues
