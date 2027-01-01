"""Checkpoint storage (readable, never writable, by workers): one JSON file replaced atomically, an append-only event log, two flocks."""
import contextlib, fcntl, hashlib, json, os, time, uuid, stat
from pathlib import Path


class DuplicateTask(Exception): pass
class ControllerBusy(Exception): pass
class InvalidTransition(Exception): pass


MOVES = {"task": {"PENDING": {"RUNNING", "CANCELLED"}, "RUNNING": {"DONE", "CANCELLED"}, "DONE": set(),
                  "CANCELLED": set()},
         "delivery": {"NONE": {"SUBMITTED"}, "SUBMITTED": {"VERIFIED", "REFUSED", "NONE"},
                      "VERIFIED": {"INTEGRATED", "SUBMITTED", "NONE", "REFUSED"}, "REFUSED": {"NONE", "SUBMITTED"},
                      "INTEGRATED": set()},
         "review": {"": {"PENDING"}, "PENDING": {"", "ACCEPTED", "CHANGES_REQUESTED", "REJECTED", "BLOCKED"},
                    "ACCEPTED": {"", "PENDING", "CHANGES_REQUESTED", "BLOCKED"}, "CHANGES_REQUESTED": {"", "PENDING"},
                    "REJECTED": {""}, "BLOCKED": {"", "PENDING"}}}


def check_moves(before, fields):
    after = {**before, **fields}
    for key, table in MOVES.items():
        old, new = before.get(key, ""), after.get(key, "")
        if old != new and new not in table.get(old, set()):
            raise InvalidTransition(f"{key}: {old or 'none'} -> {new or 'none'}")
    if after.get("delivery") == "INTEGRATED" and before.get("delivery") != "INTEGRATED" and after.get("review") != "ACCEPTED":
        raise InvalidTransition("integration without an accepted review")
    if after.get("task") == "DONE" and after.get("delivery") != "INTEGRATED":
        raise InvalidTransition("done without integration")


def read_regular(path, limit=1 << 20):
    """Bytes of a file someone else wrote, or None. Only regular files: a fifo or link would block or redirect."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as f:              # what was opened is what is judged: the name may already mean something else
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            data = f.read(limit + 1)
            return data if len(data) <= limit else None
    except OSError:
        return None


def flush(f):
    """On disk before anything else is written: a power cut leaves unflushed files empty."""
    f.flush()
    os.fsync(f.fileno())


def atomic(path, data):
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w") as f:
        f.write(json.dumps(data, indent=1))
        flush(f)
    os.replace(tmp, path)


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        for d in (self.root, self.root / "outbox", self.root / "worktrees"):
            d.mkdir(parents=True, exist_ok=True)

    def load(self):
        try:
            return json.loads((self.root / "state.json").read_text())
        except FileNotFoundError:
            return {"tasks": {}}

    @contextlib.contextmanager
    def _flock(self, name, flags=fcntl.LOCK_EX):
        with open(self.root / name, "w") as f:
            try:
                fcntl.flock(f, flags)
            except BlockingIOError:
                raise ControllerBusy(str(self.root)) from None
            yield

    def controller_lock(self):
        return self._flock("controller.lock", fcntl.LOCK_EX | fcntl.LOCK_NB)

    def event(self, task, what, detail=""):
        with open(self.root / "events.jsonl", "a") as f:
            f.write(json.dumps({"ts": round(time.time(), 1), "task": task, "event": what, "detail": detail}) + "\n")
            flush(f)

    def add(self, tid, prompt, deps, scope, digest, priority=0, mission="", sprint="", needs=()):
        with self._flock("state.lock"):
            data = self.load()
            if tid in data["tasks"]:
                raise DuplicateTask(tid)
            if missing := [d for d in deps if d not in data["tasks"]]:
                raise ValueError(f"unknown dependencies: {missing}")
            if same := [i for i, t in data["tasks"].items() if t["task"] != "CANCELLED" and not t.get("superseded") and (t["prompt"], t["scope"]) == (prompt, scope)]:
                raise DuplicateTask(f"{same[0]} already has this text and scope")
            data["tasks"][tid] = {"task": "PENDING", "delivery": "NONE", "prompt": prompt, "deps": deps, "scope": scope,
                                  "digest": digest, "session": str(uuid.uuid4()), "crashes": 0, "refusals": 0,
                                  "attention": "",
                                  "review": "", "priority": priority, "mission": mission, "sprint": sprint,
                                  "evidence_refs": [], "needs": list(needs)}
            atomic(self.root / "state.json", data)
        self.event(tid, "added")

    def update(self, tid, **fields):
        with self._flock("state.lock"):
            data = self.load()
            t = data["tasks"][tid]
            changed = {k: v for k, v in fields.items() if t.get(k) != v}
            check_moves(t, fields)
            if not changed:
                return                              # an unchanged ledger is not rewritten (and fsynced) again
            t.update(fields)
            atomic(self.root / "state.json", data)
        for key in ("task", "delivery", "review", "attention"):
            if changed.get(key):
                self.event(tid, key, changed[key])

    def meta(self, **fields):
        """Project-wide facts (integration head, role sessions, admission)."""
        with self._flock("state.lock"):
            data = self.load()
            if all(k in data and data[k] == v for k, v in fields.items()):
                return
            data.update(fields)
            atomic(self.root / "state.json", data)

    def outbox(self, tid):
        d = self.root / "outbox" / tid
        d.mkdir(parents=True, exist_ok=True)
        return d

    def drop_handoff(self, tid):
        (self.outbox(tid) / "handoff.json").unlink(missing_ok=True)

    def read_outbox(self, tid, name, limit=1 << 20):
        """A worker-written file, or None. Only regular files: a fifo or link would block or redirect the read."""
        return read_regular(self.outbox(tid) / name, limit)

    def read_handoff(self, tid):
        """(record or None, digest): a broken file is a record the gates will refuse, never a crash."""
        raw = self.read_outbox(tid, "handoff.json")
        if raw is None:
            return None, ""
        try:
            record = json.loads(raw)
            assert isinstance(record, dict)
        except (ValueError, AssertionError):
            record = {}
        return record, hashlib.sha256(raw).hexdigest()
