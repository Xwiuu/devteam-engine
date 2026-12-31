"""Which model a task gets, when the owner allows more than one. Off unless `dte adaptive ladder` names the models, from
the cheapest to the most capable. Rules, not a model's opinion; each choice is recorded with its reason.

Start on the first rung. Start higher when the change is sensitive or the mission risky, or when this project's own
record shows the first rung is usually sent back. Climb one rung each time the work is sent back. Never a model the
owner's policy forbids, and never down within a task."""
import json, re
from pathlib import Path

from . import modes
from .store import atomic

DEFAULTS = {"ladder": [], "recall": False}
ENOUGH, HALF = 5, 0.5                       # fewer finished tasks than this say nothing about a model


def load(state):
    """A broken file raises: it must not silently change which model is paid for."""
    try:
        return {**DEFAULTS, **json.loads((Path(state) / "adaptive.json").read_text())}
    except FileNotFoundError:
        return dict(DEFAULTS)


def save(state, **fields):
    ladder = fields.get("ladder", [])
    if bad := [m for m in ladder if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,60}", m)]:
        raise ValueError(f"not a model name: {', '.join(bad)}")
    if len(set(ladder)) != len(ladder):
        raise ValueError("a ladder names each model once, from the cheapest to the most capable")
    atomic(Path(state) / "adaptive.json", {**load(state), **fields})


def allowed(ladder, api_model):
    """The broker refuses any model whose name does not contain the policy's `api_model`."""
    return [m for m in ladder if not api_model or api_model in m]


def sent_back(t):
    return t.get("refusals", 0) + t.get("rounds", 0) + bool(t.get("replaced", 0))


def record(tasks):
    """{model: (accepted at the first try, finished)} over the tasks that began on that model."""
    out = {}
    for t in tasks.values():
        if t.get("models") and t.get("delivery") in ("INTEGRATED", "REFUSED"):
            first, whole = out.get(t["models"][0], (0, 0))
            out[t["models"][0]] = (first + (t["delivery"] == "INTEGRATED" and not sent_back(t)), whole + 1)
    return out


def choose(t, ladder, tasks, assessment=None):
    """(model, why), or (None, "") when there is no ladder."""
    if not ladder:
        return None, ""
    top, risk = len(ladder) - 1, (assessment or {}).get("risk", "medium")
    documents = all(modes.quality.is_document(s) for s in t["scope"])
    rung, why = 0, "documentation: first rung" if documents else f"{risk} risk: first rung"
    if not documents:
        if risk == "critical":
            rung, why = top, "critical mission: top rung"
        elif risk == "high" or modes.sensitive(t["scope"]):
            rung, why = 1, "sensitive change: second rung" if risk != "high" else "high risk: second rung"
        good, whole = record(tasks).get(ladder[min(rung, top)], (0, 0))
        if rung < top and whole >= ENOUGH and good / whole < HALF:
            rung, why = rung + 1, f"{ladder[rung]} got {good} of {whole} right at the first try here: one rung higher"
    if back := sent_back(t):
        rung, why = rung + back, f"sent back {back} time(s): {back} rung(s) higher"
    if t.get("model") in ladder and ladder.index(t["model"]) > rung:
        return t["model"], t.get("model_why", "")
    return ladder[min(rung, top)], why
