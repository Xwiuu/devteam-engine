"""Who does what: each role with its provider, model and substitutes, per project, and presets to reuse. A role (identity.py) says what
is expected; this says who answers for it. No team set: Claude in every role, as always. Only the owner writes here."""
import contextlib, json, re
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
_team = lambda lead, rest, coder: {r: _claude(lead if r == "CTO" else coder if r == "DEVELOPERS" else rest) for r in ROLES}
# who is proposed for each role, in order of preference: the strong model decides, another company's writes, and a third one reviews. Only a
# proposal: it is shown role by role and nothing is used before the owner says yes
WISHES = {"CTO": ("claude:opus", "codex", "agy"), "PRINCIPAL_ENGINEER": ("claude:sonnet", "codex", "agy"), "REVIEWER": ("codex", "claude:sonnet", "agy"),
          "DEVELOPERS": ("agy", "codex", "claude:sonnet"), "DEVOPS": ("kimi", "codex", "agy", "claude:sonnet"), "QA": ("codex", "agy", "claude:sonnet"),
          "SECURITY": ("agy", "codex", "claude:sonnet"), "RELEASE": ("codex", "agy", "claude:sonnet"), "RESEARCH_LEAD": ("claude:sonnet", "agy", "codex")}
SUBSTITUTED = ("REVIEWER", "DEVELOPERS")                  # the roles that use the most of a plan get a second one from the start
BUILTIN = {
    "economy": _team("sonnet", "sonnet", "haiku"),
    "balanced": _team("opus", "sonnet", "sonnet"),
    "maximum-quality": _team("opus", "opus", "opus"),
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
    return {r: check(r, stored[r]) if r in stored else {"provider": "claude", "model": None, "fallback": []} for r in ROLES} if stored else {}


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
    _refuse(state, _refused(state) - {s["provider"] for e in checked.values() for s in (e, *e["fallback"])})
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
    atomic(Path(state) / "team.json", {})               # Claude in every role is a choice too: the default team does not come over it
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


def _refused(state):
    with contextlib.suppress(FileNotFoundError):
        return set(json.loads((Path(state) / "team-refused.json").read_text()))
    return providers.disabled(state)                     # by a version that did not keep this list


def _refuse(state, names):
    if names != _refused(state):
        atomic(Path(state) / "team-refused.json", sorted(names))


def unwelcome(state):
    """Providers of the default team that the owner disabled by name in this project, which has no team of its own."""
    if (Path(state) / "team.json").exists():
        return []
    return sorted(_refused(state) & {s["provider"] for e in default(state).values() for s in (e, *e["fallback"])})


def directly(state, name, wanted=True):
    """The owner authorized, or refused, this provider by name: no longer the team's doing."""
    _refuse(state, _refused(state) - {name} if wanted else _refused(state) | {name})
    if name in (granted := _granted(state)):
        atomic(Path(state) / "team-granted.json", [n for n in granted if n != name])


def _presets(state):
    return Path(state).parent / "presets.json"          # beside the projects: shared by them


def _own(state):
    try:
        return json.loads(_presets(state).read_text())
    except FileNotFoundError:
        return {}


def presets(state):
    """The built-in ones, and the owner's: one they saved before a built-in had its name stays theirs."""
    return {**BUILTIN, **_own(state)}


def keep(state, name):
    if not NAME.fullmatch(name) or name in BUILTIN:
        raise Wrong(f"{name!r} cannot name a preset")
    if not (now := load(state)):
        raise Wrong("no team set to keep")
    # an accepted risk belongs to the project it was accepted in
    bare = {r: {**e, "fallback": [{k: f[k] for k in ("provider", "model")} for f in e["fallback"]]} for r, e in now.items()}
    atomic(_presets(state), {**_own(state), name: bare})


def apply(state, name):
    found = presets(state)
    if name not in found:
        raise Wrong(f"no preset {name!r}; there are: {', '.join(found)}")
    return save(state, found[name])


def propose(standing, near=()):
    """A team from what this computer has: {provider: state}. Who is ready, or signed in on this computer and so one step away (`near`), comes
    first; then who has no sign-in yet. The others are left out."""
    def rank(name):
        return 0 if standing.get(name) == "Login required" and name in near else {"Ready": 0, "Restricted": 0, "Login required": 1}.get(standing.get(name), 9)
    out = {}
    for role, wishes in WISHES.items():
        able = [w for w in wishes if rank(parse(w)["provider"]) < 9]
        able.sort(key=lambda w: rank(parse(w)["provider"]))                      # stable: the preference decides among equals
        if able:
            spare = [w for w in able[1:] if role in SUBSTITUTED and standing[parse(w)["provider"]] == "Ready" and not providers.SPECS[parse(w)["provider"]].attended]
            out[role] = {**parse(able[0]), "fallback": [parse(w) for w in spare[:1]]}
    return out if len(out) == len(ROLES) else {}


def _default(state):
    return Path(state).parent / "default-team.json"


def default(state):
    """The team the owner chose for every new project, or {}. One that no longer holds is not half used."""
    try:
        stored = json.loads(_default(state).read_text())
        return {r: check(r, stored[r]) for r in ROLES}
    except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def use(state, entries, always=False):
    """The whole team at once, as the owner confirmed it. `always`: new projects begin with it, with what was accepted here."""
    if not isinstance(entries, dict) or set(entries) != set(ROLES) or not all(isinstance(e, dict) for e in entries.values()):
        raise Wrong(f"a team names every role: {', '.join(ROLES)}")
    now = save(state, entries)
    if always:
        atomic(_default(state), now)
    return now


def forget_default(state):
    _default(state).unlink(missing_ok=True)


def adopt(state):
    """A project nobody gave a team gets the owner's default one. True when it did."""
    if (Path(state) / "team.json").exists() or unwelcome(state) or not (chosen := default(state)):
        return False
    save(state, chosen)
    return True


def parse(text):
    """`provider` or `provider:model`."""
    provider, _, model = text.partition(":")
    return {"provider": provider, "model": model or None}
