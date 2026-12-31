"""Sprint progression: PLAN -> WORK -> REVIEW -> INTEGRATION (derived from the tasks), then gates whose engines
do not exist yet (S08-S10). Those are never approved by the system; a person records a decision, in order, bound
to the integrated revision."""
import time

DERIVED = ("PLAN", "WORK", "REVIEW", "INTEGRATION")
GATES = ("DEVOPS", "QA", "SECURITY", "RELEASE", "CTO_FINAL")
VERDICTS = ("APPROVED", "REFUSED")


def _derived(tasks):
    done = bool(tasks) and all(t["task"] == "DONE" for t in tasks.values())
    return {"PLAN": bool(tasks),
            "WORK": bool(tasks) and all(t["task"] == "DONE" or t["delivery"] == "VERIFIED" for t in tasks.values()),
            "REVIEW": bool(tasks) and all(t["task"] == "DONE" or t.get("review") == "ACCEPTED" for t in tasks.values()),
            "INTEGRATION": done}


def progress(data, head):
    """[(stage, status)]: DONE, OPEN, WAITING, NOT_QUALIFIED (awaiting a person), APPROVED/REFUSED (manual), STALE."""
    out, open_before = [], False
    for stage, finished in _derived(data["tasks"]).items():
        out.append((stage, "DONE" if finished else "WAITING" if open_before else "OPEN"))
        open_before = open_before or not finished
    for gate in GATES:
        record = data.get("gates", {}).get(gate)
        if open_before:
            status = "WAITING"
        elif not record:
            status = "NOT_QUALIFIED"
        elif record["sha"] != head:
            status = "STALE"
        else:
            status = f"{record['verdict']} (manual)"
        out.append((gate, status))
        open_before = open_before or status != "APPROVED (manual)"
    return out


def decide(data, gate, verdict, head, evidence):
    """Return the new gate records, or raise. Recording is all this does: nothing is qualified by it."""
    if gate not in GATES or verdict not in VERDICTS:
        raise ValueError(f"gate is one of {GATES}, verdict one of {VERDICTS}")
    if not _derived(data["tasks"])["INTEGRATION"]:
        raise ValueError("nothing to gate: not every task is integrated")
    if not evidence.strip():
        raise ValueError("a decision needs evidence")
    status = dict(progress(data, head))
    for earlier in GATES[:GATES.index(gate)]:
        if status[earlier] != "APPROVED (manual)":
            raise ValueError(f"{earlier} has to be approved first (it is {status[earlier]})")
    gates = {k: v for k, v in data.get("gates", {}).items() if GATES.index(k) < GATES.index(gate)}
    gates[gate] = {"verdict": verdict, "sha": head, "evidence": evidence[:500], "by": "operator",
                   "ts": round(time.time(), 1)}
    return gates
