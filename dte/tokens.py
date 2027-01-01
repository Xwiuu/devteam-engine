"""Token accounting from what providers report. Nothing is estimated: a session with no figures is UNKNOWN, a
provider whose adapter cannot read them is NOT_AVAILABLE, and a total that misses either is PARTIAL."""
KEYS = ("input_tokens", "output_tokens", "cache_write_tokens", "cache_read_tokens")
REPORTED, PARTIAL, UNKNOWN, NOT_AVAILABLE = "REPORTED", "PARTIAL", "UNKNOWN", "NOT_AVAILABLE"


def session(adapter, sid):
    """(status, figures or None) of one session."""
    if not adapter or "usage" not in adapter.capabilities:
        return NOT_AVAILABLE, None
    figures = adapter.usage(sid)
    return (REPORTED, figures) if figures else (UNKNOWN, None)


def total(entries):
    """Sum of [(status, figures)]; a key nobody reported stays None."""
    out = {}
    for key in KEYS:
        found = [f[key] for _, f in entries if f and f.get(key) is not None]
        out[key] = sum(found) if found else None
    statuses = {s for s, _ in entries}
    out["status"] = (statuses.pop() if len(statuses) == 1 else PARTIAL if REPORTED in statuses
                     else UNKNOWN)
    return out


def figures(entry):
    return " ".join(f"{k.removesuffix('_tokens')}={'-' if entry[k] is None else entry[k]}" for k in KEYS) \
        + f" [{entry['status']}]"


def sessions(t, seats={}):
    """[(agent, provider, session)] of everything that worked on one task."""
    out = [("WORKER", e["provider"], e["session"]) for e in t.get("executions", [])]
    out += [("PRINCIPAL_ENGINEER", seats.get(s, {}).get("provider", "claude"), s) for s in t.get("review_sessions", [])]
    return list(dict.fromkeys(out))


def account(data, adapters):
    groups = {"tasks": {}, "agents": {}, "sprints": {}, "providers": {}}
    def add(kind, name, entry):
        groups[kind].setdefault(name, []).append(entry)
    for tid, t in data["tasks"].items():
        for agent, provider, sid in sessions(t, data.get("seats", {})):
            entry = session(adapters.get(provider), sid)
            for kind, name in (("tasks", tid), ("agents", agent), ("sprints", t.get("sprint") or "-"),
                               ("providers", provider)):
                add(kind, name, entry)
    asked = data.get("consultations", [])                 # the CTO and the PE of a mission
    for c in asked:
        provider = c.get("provider", "claude")
        entry = session(adapters.get(provider), c["session"])
        for kind, name in (("agents", f"{c['unit']} {c['phase'].lower()}"), ("sprints", c["mission"]), ("providers", provider)):
            add(kind, name, entry)
    for role, sid in data.get("roles", {}).items():       # current permanent panes (idle ones included)
        if any(c["session"] == sid for c in asked):
            continue
        provider = data.get("seats", {}).get(sid, {}).get("provider", "claude")
        entry = session(adapters.get(provider), sid)
        add("agents", f"role {role}", entry)
        add("providers", provider, entry)
    return {kind: {name: total(entries) for name, entries in found.items()} for kind, found in groups.items()}
