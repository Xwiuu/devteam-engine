"""What this project learned the hard way: why work was refused, sent back or could not be done. Written by the
controller at those moments and kept across missions in one append-only file. Recall is lexical (BM25 over words and the
parts of identifiers, with weight for shared paths): no embedding model, no network, nothing to install.

A lesson quotes agents and test output, so it is data, never an instruction: the context puts it inside the DATA block."""
import hashlib, json, math, re, time
from collections import Counter
from pathlib import Path

from . import context
from .quality import redact
from .store import flush, read_regular

FILE, LIMIT, KINDS = "memory.jsonl", 16 << 20, ("refused", "changes", "blocked", "no-go")
TEXT, SHOWN, MOST = 1200, 500, 3
WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
COMMON = frozenset("a an and are as at be by for from has have in into is it its not of on or that the this to was were will with "
                   "o os as um uma de do da dos das em no na nos nas e ou que para por com se test tests file files line".split())


def words(text):
    """Lower-case parts: `read_regularFile` is read, regular, file."""
    return [w for w in (m.lower() for m in WORD.findall(text)) if len(w) > 1 and w not in COMMON]


def _rows(state):
    raw = read_regular(Path(state) / FILE, LIMIT) or b""
    for line in raw.decode(errors="replace").split("\n"):
        try:
            row = json.loads(line)
            if isinstance(row, dict) and "id" in row:
                yield row
        except ValueError:
            continue                                    # a torn line is not a lesson


def load(state):
    kept = {}
    for row in _rows(state):
        if row.get("forget"):
            kept.pop(row["id"], None)
        elif all(isinstance(row.get(k), t) for k, t in (("text", str), ("scope", list), ("kind", str), ("task", str))):
            kept[row["id"]] = row
    return list(kept.values())


def _append(state, row):
    path = Path(state) / FILE
    if path.exists() and path.stat().st_size >= LIMIT:
        raise ValueError(f"{path} is full")
    torn = path.exists() and path.stat().st_size and not path.read_bytes().endswith(b"\n")
    with open(path, "a") as f:
        f.write("\n" * bool(torn) + json.dumps(row) + "\n")
        flush(f)


def learn(state, kind, task, scope, text):
    """Keep one lesson; the same words about the same files are the same lesson. Returns its id, or None if known."""
    text = " ".join(str(redact(text)).split())[:TEXT].encode(errors="replace").decode()     # half a character is valid JSON
    lid = hashlib.sha256(json.dumps([kind, sorted(scope), text]).encode()).hexdigest()[:12]
    if not text or any(r["id"] == lid for r in load(state)):
        return None
    _append(state, {"id": lid, "ts": round(time.time()), "kind": kind, "task": task, "scope": list(scope), "text": text})
    return lid


def forget(state, lid):
    if not any(r["id"] == lid for r in load(state)):
        raise ValueError(f"no lesson {lid}")
    _append(state, {"id": lid, "forget": True})


def search(lessons, query, scope=(), most=MOST):
    """[(score, lesson)], best first. Only lessons that share a word with the query or touch its files."""
    docs = [Counter(words(r["text"]) + words(" ".join(r["scope"]))) for r in lessons]
    if not docs:
        return []
    size, mean = len(docs), sum(sum(d.values()) for d in docs) / len(docs) or 1
    seen, found = Counter(w for d in docs for w in d), []
    for r, d in zip(lessons, docs):
        length = sum(d.values())
        score = sum(math.log(1 + (size - seen[w] + .5) / (seen[w] + .5)) * d[w] * 2.2 / (d[w] + 1.2 * (.25 + .75 * length / mean))
                    for w in sorted(set(words(query))) if w in d)
        if scope and r["scope"] and context.touches(r["scope"], scope):
            score += 2
        if score > 0:
            found.append((round(score, 3), r))
    return sorted(found, key=lambda x: (-x[0], -x[1].get("ts", 0)))[:most]


def recall(state, tid, prompt, scope):
    """Lines for a worker's context: what went wrong near these files or words, except in this very task."""
    others = [r for r in load(state) if r["task"] != tid]
    return [f"{r['kind']} in earlier task {r['task']} ({', '.join(r['scope'])[:120]}): {r['text'][:SHOWN]}"
            for _, r in search(others, prompt, scope)]
