"""How large a team a mission gets: the smallest that can do it. Pure functions; the owner's worker ceiling, memory and
CPU still apply on top (docs/dte-s17/plan.md)."""
import re

from fnmatch import fnmatchcase

from . import quality, scheduler

WORKERS = {"SOLO": 1, "PAIR": 2, "ELASTIC": 6, "MISSION_CRITICAL": 3}
MODES = tuple(WORKERS)
COMPLEXITY, RISK = ("low", "medium", "high"), ("low", "medium", "high", "critical")
# paths where a mistake costs more than the change: these are reviewed on their own, whatever a model thinks of the risk
SENSITIVE = re.compile(r"(^|[/_.-])(o?auth2?|authn|authz|authenticat\w*|authori[sz]\w*|login|crypto|cryptography|security|secrets?|credentials?|passwords?|tokens?|payments?|billing"
                       r"|migrations?|permissions?|sandbox)([/_.-]|$)|^\.github/workflows/|(^|/)Dockerfile", re.I)


def assessment(reply):
    """What the CTO thinks of the mission. Anything missing or unknown is `medium`: not small, not alarming."""
    of = lambda key, allowed: reply[key] if reply.get(key) in allowed else "medium"
    return {"complexity": of("complexity", COMPLEXITY), "risk": of("risk", RISK)}


def sensitive(paths):
    return [p for p in paths if SENSITIVE.search(p)]


def width(items):
    """Most tasks the scheduler could have open at once, if each wave finished together."""
    left = {i["id"]: {"task": "PENDING", "scope": i["scope"], "priority": i.get("priority", 0),
                      "deps": [d for d in i["deps"] if any(d == x["id"] for x in items)]} for i in items}
    most = 0
    while wave := scheduler.ready(left)[0]:
        most = max(most, len(wave))
        for tid in wave:
            left[tid]["task"] = "DONE"
    return most


def fits_solo(assessed, items):
    return (len(items) == 1 and assessed["complexity"] != "high" and assessed["risk"] in ("low", "medium")
            and not sensitive(items[0]["scope"]))


def choose(assessed, items):
    """(mode, why) of a plan."""
    said = f"complexity {assessed['complexity']}, risk {assessed['risk']}"
    if assessed["risk"] == "critical":
        return "MISSION_CRITICAL", said
    if fits_solo(assessed, items):
        return "SOLO", f"{said}, one task"
    together = width(items)
    return ("ELASTIC" if together > 2 else "PAIR"), f"{said}, {len(items)} task(s), {together} at once"


def raised(current, new):
    """A mission planned again never gets a smaller team, and one that failed alone gets at least a reviewer."""
    if not current:
        return new
    return max(current if current != "SOLO" else "PAIR", new, key=MODES.index)


def review_waiver(mode, assessed, changed, changes_tests=()):
    """Why one delivery needs no review of its own, or "". The final decision still reads it, and no gate is skipped."""
    if mode == "MISSION_CRITICAL" or assessed["risk"] in ("high", "critical") or sensitive(changed) \
            or any(fnmatchcase(f, g) for f in changed for g in changes_tests):
        return ""
    if changed and all(quality.is_document(f) for f in changed):
        return "documentation only: read by the final decision, not reviewed on its own"
    if mode == "SOLO":
        return "SOLO: the final decision reviews this same change"
    return ""
