"""Structured handoffs between roles and the evidence behind them. Written only by the controller and the
operator's commands; workers cannot write here (the state directory is read-only to them)."""
import hashlib, json, time
from pathlib import Path

from .quality import redact
from .store import atomic, flush


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


class Records:
    def __init__(self, state):
        self.root = Path(state)
        self.log = self.root / "handoffs.jsonl"

    def handoffs(self, task=None):
        try:
            lines = self.log.read_text().split("\n")
        except FileNotFoundError:
            return []
        rows = []
        for line in lines:
            try:
                row = json.loads(line)
                if task in (None, row["task"]):
                    rows.append(row)
            except (ValueError, KeyError, TypeError):
                continue                                    # a torn line is not an event
        return rows

    def handoff(self, source, target, task, state, candidate="", evidence="", next_action="", blocking=""):
        """Append one event; the same content is the same event and is not repeated."""
        row = dict(source=source, target=target, task=task, state=state, candidate=candidate or "",
                   evidence=evidence, next_action=next_action, blocking=redact(blocking))
        row["event_id"] = _digest(row)[:16]
        if any(r.get("event_id") == row["event_id"] for r in self.handoffs()):
            return None
        torn = self.log.exists() and not self.log.read_bytes().endswith(b"\n")
        with open(self.log, "a") as f:
            f.write(("\n" if torn else "") + json.dumps({**row, "ts": round(time.time(), 1)}) + "\n")
            flush(f)
        return row["event_id"]

    def intact(self, ref):
        """Does the evidence file still hold what was recorded under its name?"""
        try:
            path = self.root / ref
            record = json.loads(path.read_text())
            digest = _digest({"kind": record["kind"], "data": record["data"]})
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return record.get("sha256") == digest and digest[:16] in path.name

    def evidence(self, task, kind, data):
        """Store once; returns its reference (path relative to the state directory)."""
        directory = self.root / "evidence" / task
        directory.mkdir(parents=True, exist_ok=True)
        data = redact(data)
        digest = _digest({"kind": kind, "data": data})
        files = sorted(directory.glob("*.json"))
        for path in files:
            if digest[:16] in path.name:
                return str(path.relative_to(self.root))
        path = directory / f"{len(files) + 1:03}-{digest[:16]}.json"
        atomic(path, {"kind": kind, "data": data, "sha256": digest, "ts": round(time.time(), 1)})
        return str(path.relative_to(self.root))
