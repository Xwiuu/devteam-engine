"""What the recorded history says about quality, time, tokens and rework. Read-only: nothing is collected, estimated
or ranked here. None (shown '-') is "not measured", never zero. Definitions and limits: docs/dte-s14/spec.md."""
import json, statistics
from collections import Counter
from pathlib import Path
from . import prices, tokens
from .store import read_regular

SMALL = 5                                   # below this many observations a figure describes, it does not compare
SEVERITIES = ("blocker", "major", "minor")
REWORK = ("refusals", "change_requests", "rejections", "crashes", "failovers", "extra_executions")


def _json(path):
    try:
        data = json.loads(read_regular(path) or b"")
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def read_events(state):
    """({task: [event]}, unreadable lines): a power cut can tear or drop the end of the log."""
    found, bad = {}, 0
    path = Path(state) / "events.jsonl"
    for line in path.read_text(errors="replace").splitlines() if path.exists() else []:
        try:
            e = json.loads(line)
            found.setdefault(e["task"], []).append((e["event"], e.get("detail")))
        except (ValueError, KeyError, TypeError):
            bad += bool(line.strip())
    return found, bad


def _facts(state, t, log):
    """One task. The log and the counters are each a lower bound (the ledger does not count a final refusal and
    resets `rounds`; the log can lose its end), so the larger is used."""
    records = [_json(Path(state) / ref) for ref in t.get("evidence_refs", [])]
    said = [r["data"] for r in records if r and r.get("kind") == "review"]
    gates = [(name, g) for r in records if r and r.get("kind") == "quality"
             for name, g in r["data"]["gates"].items() if name != "REVIEW"]           # verdicts are read from `said`
    seen, decided = Counter(e for e, _ in log), Counter(v["decision"] for v in said)
    logged = Counter(d for e, d in log if e == "review")
    last = {e: d for e, d in log if e in ("task", "delivery")}
    lost = any(last.get(k, first) != t.get(k, first) for k, first in (("task", "PENDING"), ("delivery", "NONE")))
    kept = bool(log) or any(records)                    # without either, what the ledger does not say is unknown
    rework = {"refusals": max(seen["refused"], t.get("refusals", 0)) if kept or "refusals" in t else None,
              "change_requests": max(logged["CHANGES_REQUESTED"], decided["CHANGES_REQUESTED"], t.get("rounds", 0))
              if kept or "rounds" in t else None,
              "rejections": max(logged["REJECTED"], decided["REJECTED"]) if kept else None,
              "crashes": t.get("crashes"), "failovers": t.get("failovers", 0),
              "extra_executions": seen["started"] - 1 if seen["started"] else None}
    integrated = t.get("delivery") == "INTEGRATED"
    sent_back = any(rework[k] for k in ("refusals", "change_requests", "rejections"))
    proven = not lost or (t.get("verdicts") == 1 and not t.get("replaced"))           # the ledger alone shows it
    return {"group": " > ".join(dict.fromkeys(e["provider"] for e in t.get("executions", []))) or t.get("provider"),
            "integrated": integrated, "lost": lost, "rework": rework, "t": t,
            "first_pass": False if sent_back else True if integrated and proven else None,
            "defects": Counter(d["severity"] for source in [*said, *(g for _, g in gates)]
                               for d in source.get("defects", [])),
            "gate_failures": Counter(name for name, g in gates if g["state"] == "FAIL"),
            "judged": any(records), "unreadable": records.count(None),
            "span": (t["first_started"], t["done_at"]) if t.get("first_started") is not None
            and t.get("done_at") is not None else None}


def _sampled(n, **values):
    return {**values, "n": n, "small_sample": n < SMALL} if n else None


def _share(facts, key):
    """Part of the start-to-done time, over the tasks where both were measured."""
    found = [(f["t"][key], f["span"][1] - f["span"][0]) for f in facts if f["span"] and f["t"].get(key) is not None]
    whole = sum(d for _, d in found)
    return _sampled(len(found), value=round(sum(v for v, _ in found) / whole, 3)) if whole else None


def _tokens(facts, adapters, reviewer, seats={}):
    def of(chosen):
        return [tokens.session(adapters.get(p), s) for f in chosen for agent, p, s in tokens.sessions(f["t"], seats)
                if (agent != "WORKER") == reviewer]
    entries, whole = of(facts), [f for f in facts if f["integrated"]]
    if not entries:
        return None
    mine = tokens.total(of(whole))
    mean = _sampled(len(whole), **{k: round(mine[k] / len(whole)) for k in tokens.KEYS if mine[k] is not None}) \
        if mine["status"] == tokens.REPORTED else None              # a mean of only what was reported misleads
    return {"total": tokens.total(entries), "per_integrated": mean}


def _summary(facts, adapters, seats={}):
    known = [f["first_pass"] for f in facts if f["first_pass"] is not None]
    spans = [f["span"][1] - f["span"][0] for f in facts if f["span"]]
    counted = {k: [f["rework"][k] for f in facts if f["rework"][k] is not None] for k in REWORK}
    judged = any(f["judged"] for f in facts)
    defects = sum((f["defects"] for f in facts), Counter())
    return {"tasks": len(facts), "integrated": sum(f["integrated"] for f in facts),
            "first_pass": _sampled(len(known), k=sum(known)),
            "defects": {s: defects[s] for s in SEVERITIES} if judged else None,
            "gate_failures": dict(sum((f["gate_failures"] for f in facts), Counter())) if judged else None,
            "duration_s": _sampled(len(spans), median=round(statistics.median(spans), 1), min=round(min(spans), 1),
                                   max=round(max(spans), 1)) if spans else None,
            "review_share": _share(facts, "review_s"), "integration_share": _share(facts, "integration_s"),
            "tokens": {"worker": _tokens(facts, adapters, False, seats), "review": _tokens(facts, adapters, True, seats)},
            "rework": {k: sum(v) if v else None for k, v in counted.items()}}


def _parallelism(facts):
    """Finished tasks open at once, on average, while at least one was open (idle gaps are not wall time)."""
    spans, wall, until = sorted(f["span"] for f in facts if f["span"]), 0, float("-inf")
    for start, end in spans:
        wall += max(0, end - max(start, until))
        until = max(until, end)
    total = sum(end - start for start, end in spans)
    return _sampled(len(spans), value=round(total / wall, 2), task_s=round(total, 1), wall_s=round(wall, 1)) \
        if wall else None


def collect(state, adapters):
    path = Path(state) / "state.json"
    data = json.loads(path.read_text()) if path.exists() else {"tasks": {}}     # a broken ledger raises, it is no zero
    log, bad = read_events(state)
    facts = {tid: _facts(state, t, log.get(tid, [])) for tid, t in data["tasks"].items()}
    groups = {}
    for f in facts.values():
        if f["group"]:
            groups.setdefault(f["group"], []).append(f)
    m = _json(Path(state) / "mission.json")
    return {"project": _summary(list(facts.values()), adapters, data.get("seats", {})),
            "providers": {name: _summary(found, adapters, data.get("seats", {})) for name, found in sorted(groups.items())},
            "not_started": sum(not f["group"] for f in facts.values()), "parallelism": _parallelism(facts.values()),
            "sessions": tokens.account(data, adapters)["providers"], "api_usage": _json(Path(state) / "api-usage.json"),
            "mission": m and {"id": m.get("id"), "phase": m.get("phase"),
                              "gates": {k: g["state"] for k, g in (m.get("gates") or {}).items()}},
            "unreadable_events": bad, "incomplete_log": [tid for tid, f in facts.items() if f["lost"]],
            "unreadable_evidence": sum(f["unreadable"] for f in facts.values())}


# ---- text
def _cell(value, form):
    return "-" if value is None else form(value) + (" *" if value.get("small_sample") else "")


def _rows(s):
    percent = lambda v: f"{v['value']:.1%} (n={v['n']})"
    yield "tasks", str(s["tasks"])
    yield "integrated", str(s["integrated"])
    yield "approved at first pass", _cell(s["first_pass"], lambda v: f"{v['k']}/{v['n']}")
    yield "defects " + "/".join(SEVERITIES), "/".join(str(s["defects"][k]) for k in SEVERITIES) \
        if s["defects"] else "-"
    yield "gate failures", "-" if s["gate_failures"] is None else \
        " ".join(f"{k}={v}" for k, v in s["gate_failures"].items()) or "0"
    yield "start to done, median", _cell(s["duration_s"], lambda v: f"{v['median']:.0f} s (n={v['n']})")
    yield "start to done, range", _cell(s["duration_s"], lambda v: f"{v['min']:.0f}-{v['max']:.0f} s")
    yield "  of it in review", _cell(s["review_share"], percent)
    yield "  of it in integration", _cell(s["integration_share"], percent)
    for who, found in s["tokens"].items():
        yield f"{who} tokens", found["total"]["status"] if found else "-"
        for k in tokens.KEYS:
            total, mean = (found["total"][k], (found["per_integrated"] or {}).get(k)) if found else (None, None)
            yield f"  {k.removesuffix('_tokens')}, total", "-" if total is None else str(total)
            yield f"  {k.removesuffix('_tokens')}, per integrated task", "-" if mean is None else \
                f"{mean} (n={found['per_integrated']['n']})" + " *" * found["per_integrated"]["small_sample"]
    for k in REWORK:
        yield k.replace("_", " "), "-" if s["rework"][k] is None else str(s["rework"][k])


def render(r):
    if not r["project"]["tasks"]:
        return "insights: no task is recorded in this project"
    columns = {"project": r["project"], **r["providers"]}
    cells = [list(_rows(s)) for s in columns.values()]
    table = [["", *columns], *([row[0][0], *(value for _, value in row)] for row in zip(*cells))]
    widths = [max(len(row[i]) for row in table) for i in range(len(columns) + 1)]
    out = ["insights: recorded facts only; '-' is not measured; no ranking, and routing does not read this",
           f"* small sample: not a comparison (n < {SMALL})", ""]
    out += ["  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip() for row in table]
    out += ["", "a column is the provider that ran the workers; `a > b` ran on both (failover) and is in neither a "
            "nor b; reviews always run on claude"]
    if r["not_started"]:
        out.append(f"not started, only in the project column: {r['not_started']}")
    out.append("tasks open at once: " + _cell(r["parallelism"], lambda v: f"{v['value']} on average ({v['task_s']} s "
                                              f"of tasks in {v['wall_s']} s, n={v['n']})"))
    out += [f"sessions the ledger names on {name} (tasks, mission planning and current roles): "
            f"{tokens.figures(v)}" for name, v in r["sessions"].items()]
    if (used := r["api_usage"]) is not None:
        out.append(f"broker, every agent, all kinds of token together: {prices.describe(used)}")
    if m := r["mission"]:
        out.append(f"mission {m['id']}: {m['phase']} " + " ".join(f"{k}={v}" for k, v in m["gates"].items()))
    lost = [f"events.jsonl misses the latest entries of {', '.join(r['incomplete_log'])}"] * bool(r["incomplete_log"])
    lost += [f"{r[k]} unreadable {what}" for k, what in (("unreadable_events", "line(s) in events.jsonl"),
                                                        ("unreadable_evidence", "evidence file(s)")) if r[k]]
    if lost:
        out.append(f"INCOMPLETE RECORD: {'; '.join(lost)}: defects, gate failures and rework are lower bounds")
    return "\n".join(out)
