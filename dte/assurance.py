"""Does the record hold together? Read-only audit of one project: each requirement of the mission down to the evidence
that shows it, and the rules the ledger must never break. It re-reads what was recorded and what git holds; it runs no
check again and judges no code."""
import json
from pathlib import Path

from . import delivery, mission
from .checkpoint import Checkpoints, in_head
from .quality import printable
from .records import Records
from .store import Store

OK, BROKEN, UNKNOWN = "OK", "BROKEN", "UNKNOWN"


def _task(p, records, tid, t):
    """[(rule, state, detail)] of one integrated task."""
    refs = t.get("evidence_refs", [])
    damaged = [r for r in refs if not records.intact(r)]
    kinds = {}
    for ref in refs:
        if ref not in damaged:
            r = json.loads((p.state / ref).read_text())
            kinds.setdefault(r["kind"], []).append(r["data"])
    out = [("evidence is as it was written", BROKEN if damaged else OK if refs else UNKNOWN,
            ", ".join(damaged) or f"{len(refs)} file(s)"),
           ("candidate is in the current branch", OK if in_head(p.repo, t.get("candidate")) else BROKEN, str(t.get("candidate"))[:12])]
    accepted = [v for v in kinds.get("review", []) if v.get("decision") == "ACCEPTED"]
    if t.get("waived"):
        out.append(("review", OK, "waived by rule: the final decision read it"))
    else:
        out.append(("review accepted, with its record", OK if accepted else BROKEN, f"{len(accepted)} accepted verdict(s)"))
    gates = (t.get("quality") or {}).get("gates", {})
    bad = [f"{k}={g['state']}" for k, g in gates.items() if g["state"] in ("FAIL", "BLOCKED")]
    out.append(("gates", BROKEN if bad else OK if gates else UNKNOWN, ", ".join(bad) or f"{len(gates)} recorded"))
    directory = p.state / "criteria" / tid
    try:
        frozen = delivery._digest(directory) == t["digest"]
    except (OSError, ValueError, KeyError):
        frozen = None
    out.append(("acceptance criteria unchanged since they were frozen", UNKNOWN if frozen is None else OK if frozen else BROKEN, t.get("digest", "")[:12]))
    body, ignored = Checkpoints(p.state, p.id).latest(tid)
    out.append(("checkpoint agrees", UNKNOWN if not body else OK if body["delivery_state"] == t["delivery"] and not ignored else BROKEN,
                f"ignored: {', '.join(ignored)}" if ignored else ""))
    return out


def _requirements(m, tasks):
    """Each acceptance item and each item of the owner's own words, and what the CTO's decision gave as its evidence."""
    spec, d, out = m.get("spec") or {}, m.get("decision") or {}, []
    for field, items in (("acceptance", spec.get("acceptance", [])), ("requirements", mission.owed(m))):
        said = {a["item"]: a["evidence"] for a in d.get(field, [])}
        gone = {int(n): f"withdrawn: {why}" for n, why in spec.get("withdrawn", {}).items()} if field == "acceptance" else {}
        out += [{"item": n, "text": text, "state": OK if said.get(n) or n in gone else UNKNOWN,
                 "evidence": gone.get(n) or said.get(n, "no decision has shown it")} for n, text in enumerate(items, 1)]
    return out


def collect(p):
    data, records, m = Store(p.state).load(), Records(p.state), mission.load(p.state)
    tasks = {tid: [dict(zip(("rule", "state", "detail"), r)) for r in _task(p, records, tid, t)]
             for tid, t in data["tasks"].items() if t["delivery"] == "INTEGRATED"}
    overall = []
    if m and m.get("decision"):
        d = m["decision"]
        overall.append({"rule": "the decision names the judged candidate", "state": OK if d["sha"] == m.get("sha") else BROKEN, "detail": d["sha"][:12]})
        if d["decision"] == "GO":
            bad = [k for k, g in (m.get("gates") or {}).items() if g["state"] not in ("PASS", "NOT_APPLICABLE")]
            overall.append({"rule": "a GO only over passing gates", "state": BROKEN if bad or not m.get("gates") else OK, "detail": ", ".join(bad)})
            overall.append({"rule": "a GO with no known departure", "state": BROKEN if d.get("departures") else OK, "detail": "; ".join(d.get("departures", []))[:200]})
    found = [r["state"] for r in [*overall, *(r for rows in tasks.values() for r in rows)]]
    traced = _requirements(m, data["tasks"]) if m and m.get("kind") != "research" else []
    return {"verdict": BROKEN if BROKEN in found else UNKNOWN if UNKNOWN in found or not found else OK,
            "mission": m and m["id"], "requirements": traced, "decision": overall, "tasks": tasks}


def render(r):
    line = lambda x: f"  {x['state']:8} {x['rule']}" + (f": {printable(x['detail'])}" if x["detail"] else "")
    out = [f"assurance: {r['verdict']} (the record re-read; no check was run again)"]
    if r["requirements"]:
        out.append(f"requirements of {r['mission']}")
        out += [f"  {x['state']:8} {x['item']}. {printable(x['text'])[:110]}\n           {printable(x['evidence'])[:160]}" for x in r["requirements"]]
    if r["decision"]:
        out += ["decision", *map(line, r["decision"])]
    for tid, rows in r["tasks"].items():
        out += [f"task {tid}", *map(line, rows)]
    if not r["tasks"]:
        out.append("no integrated task to check")
    return "\n".join(out)
