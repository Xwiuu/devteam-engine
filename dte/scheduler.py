"""Which tasks may run: dependency graph, scope conflicts and order. Pure functions over the ledger's tasks."""


def overlap(a, b):
    """Can one path match both globs? `*` also crosses `/` (as in the scope check); `[...]` counts as any char."""
    def tokens(p):
        out, i = [], 0
        while i < len(p):
            end = p.find("]", i + 2) if p[i] == "[" else -1
            out.append("?" if end > 0 else p[i])
            i = end + 1 if end > 0 else i + 1
        return out
    x, y, seen = tokens(a), tokens(b), {}

    def walk(i, j):
        if (i, j) not in seen:
            if i == len(x) or j == len(y):
                seen[i, j] = all(c == "*" for c in x[i:]) and all(c == "*" for c in y[j:])
            elif x[i] == "*":
                seen[i, j] = walk(i + 1, j) or walk(i, j + 1)
            elif y[j] == "*":
                seen[i, j] = walk(i, j + 1) or walk(i + 1, j)
            else:
                seen[i, j] = (x[i] == y[j] or "?" in (x[i], y[j])) and walk(i + 1, j + 1)
        return seen[i, j]
    return walk(0, 0)


def conflicts(a, b):
    return any(overlap(x, y) for x in a for y in b)


def problems(tasks):
    """Tasks that can never run as recorded: missing dependency, cycle, or depending on one of those."""
    bad = {tid: f"unknown dependencies: {m}" for tid, t in tasks.items()
           if (m := [d for d in t["deps"] if d not in tasks])}
    bad |= {tid: f"depends on a cancelled task: {m}" for tid, t in tasks.items() if tid not in bad
            if (m := [d for d in t["deps"] if tasks[d].get("task") == "CANCELLED"])}
    sound = set()
    while True:
        more = {tid for tid, t in tasks.items() if tid not in sound and tid not in bad and set(t["deps"]) <= sound}
        if not more:
            break
        sound |= more
    for tid, t in tasks.items():
        if tid in sound or tid in bad:
            continue
        stack, seen = list(t["deps"]), set()
        while stack:
            d = stack.pop()
            if d not in seen and d in tasks:
                seen.add(d)
                stack += tasks[d]["deps"]
        bad[tid] = "dependency cycle" if tid in seen else "depends on a task that can never run"
    return bad


def working(tasks):
    """Tasks that have (or should have) a worker: the ones that use capacity."""
    return [tid for tid, t in tasks.items() if t["task"] == "RUNNING" and t["delivery"] in ("NONE", "SUBMITTED")
            and not t.get("held") and not t.get("stuck")]


def dependents(tasks, tid):
    found, frontier = set(), {tid}
    while frontier:
        frontier = {i for i, t in tasks.items() if set(t["deps"]) & frontier} - found
        found |= frontier
    return len(found)


def ready(tasks):
    """(ids that may start now, in order; {id: why not} for pending ones held back by the graph or scope)."""
    blocked = problems(tasks)
    held = {tid: t["scope"] for tid, t in tasks.items() if t["task"] == "RUNNING"}
    order = list(tasks)
    candidates = [tid for tid, t in tasks.items() if t["task"] == "PENDING" and tid not in blocked
                  and all(tasks[d]["task"] == "DONE" for d in t["deps"])]
    candidates.sort(key=lambda i: (-tasks[i].get("priority", 0), -dependents(tasks, i), order.index(i)))
    chosen = []
    for tid in candidates:
        if other := next((o for o, s in held.items() if conflicts(tasks[tid]["scope"], s)), None):
            blocked[tid] = f"scope conflicts with {other}"
            continue
        chosen.append(tid)
        held[tid] = tasks[tid]["scope"]
    return chosen, blocked
