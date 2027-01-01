"""Who does what: each role with its provider, model and substitutes, per project, and presets to reuse. A role (identity.py) says what
is expected; this says who answers for it. No team set: Claude in every role, as always. Only the owner writes here."""
import json, re
from pathlib import Path
from . import providers
from .store import atomic

ROLES = ("CTO", "PRINCIPAL_ENGINEER", "REVIEWER", "DEVELOPERS", "DEVOPS", "QA", "SECURITY", "RELEASE", "RESEARCH_LEAD")
WORKING = ("CTO", "PRINCIPAL_ENGINEER", "REVIEWER", "DEVELOPERS", "RESEARCH_LEAD")      # a mission starts these on its own
NAME = re.compile(r"[\w][\w .-]{0,39}")
MODEL = re.compile(r"[A-Za-z0-9][\w./:@\[\]-]{0,99}")
MAX_FALLBACKS = 3
_claude = lambda model: {"provider": "claude", "model": model, "fallback": []}
_one = lambda provider, *fallback: {"provider": provider, "model": None, "fallback": [{"provider": f, "model": None} for f in fallback]}
BUILTIN = {
    "claude": {r: _claude("opus" if r == "CTO" else "sonnet") for r in ROLES},
    "multi-provider": {"CTO": _claude("opus"), "PRINCIPAL_ENGINEER": _claude("sonnet"), "REVIEWER": _claude("sonnet"), "RESEARCH_LEAD": _claude("sonnet"),
                       "DEVELOPERS": _one("agy", "codex"), "DEVOPS": _one("kimi"), "QA": _one("codex"), "SECURITY": _one("agy"), "RELEASE": _one("codex")},
}


class Wrong(ValueError): pass


def _seat(s, role):
    name, model = s.get("provider"), s.get("model") or None
    if name not in providers.SPECS:
        raise Wrong(f"{role}: unknown provider {name!r}; known: {', '.join(providers.SPECS)}")
    if model is not None and (not isinstance(model, str) or not MODEL.fullmatch(model)):
        raise Wrong(f"{role}: {model!r} is not a model name")
    spec = providers.SPECS[name]
    if name == "ollama" or (spec.attended and role in WORKING):
        raise Wrong(f"{role} cannot use {spec.label}: {spec.attended}")
    return {"provider": name, "model": model}


def check(role, entry):
    """The entry in its one valid form, or Wrong with what to change."""
    if role not in ROLES:
        raise Wrong(f"unknown role {role!r}; roles: {', '.join(ROLES)}")
    fallback = entry.get("fallback") or []
    if len(fallback) > MAX_FALLBACKS:
        raise Wrong(f"{role}: at most {MAX_FALLBACKS} substitutes")
    out = {**_seat(entry, role), "fallback": [{**_seat(f, role), "accepted": bool(f.get("accepted"))} for f in fallback]}
    names = [out["provider"], *(f["provider"] for f in out["fallback"])]
    if len(set(names)) < len(names):
        raise Wrong(f"{role}: a provider appears twice")
    return out


def weaker(entry, seat):
    """Why this substitute may not take over by itself, or "". Isolation is never lowered without the owner having said so."""
    if seat.get("accepted") or providers.SPECS[entry["provider"]].protection == providers.SPECS[seat["provider"]].protection \
            or providers.SPECS[seat["provider"]].protection == providers.BROKERED:
        return ""
    return "its login is visible to the agent and the first choice's is not: accept it with --accept-exposed-login"


def load(state):
    """{role: entry} for every role, or {} when no team was set. A broken file raises: it must not silently change who works."""
    try:
        stored = json.loads((Path(state) / "team.json").read_text())
    except FileNotFoundError:
        return {}
    return {r: check(r, stored[r]) if r in stored else {"provider": "claude", "model": None, "fallback": []} for r in ROLES}


def seats(state, role):
    """Who may sit there, first choice first, each with why it may not (`refused`). [] without a team."""
    entry = load(state).get(role)
    if not entry:
        return []
    return [{"provider": entry["provider"], "model": entry["model"], "refused": ""},
            *({"provider": f["provider"], "model": f["model"], "refused": weaker(entry, f)} for f in entry["fallback"])]


def save(state, entries):
    """Write some roles, and authorize the providers they name: choosing one for a role is the owner's authorization to use it."""
    checked = {r: check(r, e) for r, e in entries.items()}
    merged = {**load(state), **checked}
    granted = set(_granted(state))
    for name in sorted({s["provider"] for e in checked.values() for s in (e, *e["fallback"])}):
        if not providers.load(state)[name]["authorized"]:
            providers.save(state, name, authorized=True)
            granted.add(name)
    atomic(Path(state) / "team.json", merged)
    _withdraw(state, granted, {s["provider"] for e in merged.values() for s in (e, *e["fallback"])})
    return merged


def clear(state):
    (Path(state) / "team.json").unlink(missing_ok=True)
    _withdraw(state, _granted(state), ())


def _granted(state):
    """Providers that only a team authorized: without it, nobody did."""
    try:
        return json.loads((Path(state) / "team-granted.json").read_text())
    except FileNotFoundError:
        return []


def _withdraw(state, granted, named):
    for name in sorted(set(granted) - set(named)):
        providers.save(state, name, authorized=False)
    atomic(Path(state) / "team-granted.json", sorted(set(granted) & set(named)))


def directly(state, name):
    """The owner authorized, or refused, this provider by name: no longer the team's doing."""
    if name in (granted := _granted(state)):
        atomic(Path(state) / "team-granted.json", [n for n in granted if n != name])


def _presets(state):
    return Path(state).parent / "presets.json"          # beside the projects: shared by them


def presets(state):
    try:
        return {**BUILTIN, **json.loads(_presets(state).read_text())}
    except FileNotFoundError:
        return dict(BUILTIN)


def keep(state, name):
    if not NAME.fullmatch(name) or name in BUILTIN:
        raise Wrong(f"{name!r} cannot name a preset")
    if not (now := load(state)):
        raise Wrong("no team set to keep")
    own = {k: v for k, v in presets(state).items() if k not in BUILTIN}
    # an accepted risk belongs to the project it was accepted in
    bare = {r: {**e, "fallback": [{k: f[k] for k in ("provider", "model")} for f in e["fallback"]]} for r, e in now.items()}
    atomic(_presets(state), {**own, name: bare})


def apply(state, name):
    found = presets(state)
    if name not in found:
        raise Wrong(f"no preset {name!r}; there are: {', '.join(found)}")
    return save(state, found[name])


def parse(text):
    """`provider` or `provider:model`."""
    provider, _, model = text.partition(":")
    return {"provider": provider, "model": model or None}
