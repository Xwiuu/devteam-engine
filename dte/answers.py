"""The form of what the CTO and the PE hand in: one schema for the CLI's structured output and for the check made here before
anything acts on an answer. What an answer decides is judged in mission.py; here only whether it can be read (docs/bench/08)."""
import itertools, json, re

from . import quality

LIMIT = 200_000                                       # bytes of an answer: ten times the largest one recorded
DECISION_LIMIT = 1 << 20                              # a decision is read as long as the file can be: what it reports must not be lost
NO_GO = re.compile(r"""["']decision["']\s{0,20}:\s{0,20}["']\s{0,20}no[\s_-]{0,5}go""", re.I)
# an item that is not met, or a finding that names an item of the owner
AGAINST = re.compile(r"""["']met["']\s{0,20}:\s{0,20}(?!["']?true\b)[^\s]|["']requirement["']\s{0,20}:\s{0,20}(?:\[[^\]]{0,200}?[1-9]|[^,}\[]{0,40}?[1-9])""", re.I)
DEEPEST = 60                                          # levels; no form here has ten
HERE = "<<HERE>>"
TYPES = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}
SHOWN = 8                                             # problems said at once


class Malformed(ValueError):
    """The answer cannot be read. It says nothing about its content."""


def _text(most, about=""):
    return {"type": "string", "minLength": 1, "maxLength": most, **({"description": about} if about else {})}


def _list(items, about="", least=0, most=None):
    return {"type": "array", "items": items, **({"minItems": least} if least else {}), **({"maxItems": most} if most else {}),
            **({"description": about} if about else {})}


def _object(required, about="", /, *, closed=True, **fields):
    return {"type": "object", "properties": fields, "required": required, **({"additionalProperties": False} if closed else {}),
            **({"description": about} if about else {})}


ANY = {"type": "string"}
ID = {"type": "string", "pattern": r"^(M[0-9]+-)?[A-Za-z0-9]{1,12}$", "description": "short: letters and digits"}
CRITERION = _object(["id", "text"], id={"type": "string", "pattern": r"^[A-Za-z0-9_-]{1,30}$"}, text=_text(4000), kind={"type": "string", "enum": list(quality.KINDS)},
                    check=_object(["run"], "how it is proven", run=_text(8000, "shell command"), stdout={"type": "string", "description": "exact output, when it matters"},
                                  exit={"type": "integer"}),
                    tests=_list(ANY, "instead of check: names of tests in the report"), justification={"type": "string", "description": "instead of check: why nothing can check it"})
TDD = _object(["required"], required={"type": "boolean"}, tests=_list(ANY, "when required: globs of the test files"),
              changes_tests=_list(ANY, "existing test files this task makes wrong"), exception={"type": "string", "description": "needed when not required: why"})
CONTRACT = _object(["objective", "criteria"], objective=_text(4000), criteria=_list(CRITERION, least=1), tdd=TDD, **{k: {} for k in sorted(quality.FIELDS - {"objective", "criteria", "tdd"})})
LINE = {"id": ID, "text": _text(4000, "what to do"), "deps": _list(ANY, "ids of the tasks it needs", most=30), "priority": {"type": "integer"}}
# what the CLI is given is stricter: it offers only what plans are asked for, and says when tests come first
ASKED_CONTRACT = _object(["objective", "criteria", "tdd"], objective=_text(4000), tdd={**TDD, "description": "code: required: true, with the globs of its tests. required: false only "
                         "when no behaviour changes, such as documentation, with the exception saying why"},
                         criteria=_list({**CRITERION, "required": ["id", "text", "check"], "properties": {k: v for k, v in CRITERION["properties"].items() if k not in ("tests", "justification")}}, least=1))
TASK = _object(["id", "text", "scope", "contract"], **LINE, scope=_list(ANY, "files or globs the task may change, tests included", least=1, most=30), contract=CONTRACT)
TEXTS = lambda about: _list(_text(1000), about, most=30)


def schema(phase, research=False, solo=False, replan=False, native=False, stacks=()):
    """The form of a specification or of a plan. The final decision has none: mission.py reads whatever it says, so that asking again
    for the form never loses a departure it reported."""
    build = {**TASK, "properties": {**TASK["properties"], **({"contract": ASKED_CONTRACT} if native else {}), **({"continues": ID} if replan else {})}}
    if phase == "PLAN":
        task = _object(["id", "text"], **LINE) if research else build
        return _object(["tasks"], closed=False, tasks=_list(task), reply={"description": "text, only with no tasks: why none can do it"})
    level = lambda *names: {"type": "string", "enum": list(names)}
    chosen = {"stack": {"type": "string", "enum": list(stacks), "description": "the language and tools this project will have"}, "stack_why": _text(1000, "why")} if stacks else {}
    return _object(["objective"], closed=False, **chosen, objective=_text(2000), requirements=TEXTS("in the owner's words; needed unless there are questions"),
                   acceptance=TEXTS("each one checkable; needed unless there are questions"), risks=TEXTS("what could go wrong"), questions=TEXTS("only for the owner to decide"),
                   findings=_list(ANY, "what whoever plans needs to know of the code, with file:line, so that it is not read twice"),
                   **({} if research else {"complexity": level("low", "medium", "high"), "risk": level("low", "medium", "high", "critical")}),
                   **({"tasks": _list(build, "one task, or left out")} if solo else {}))


def problems(value, form, at=""):
    """Every way `value` departs from `form`, with its place. Only the keywords used above."""
    here, kind = at or "the answer", form.get("type")
    if kind and (not isinstance(value, TYPES[kind]) or (kind == "integer" and isinstance(value, bool))):
        given = next((k for k, t in TYPES.items() if isinstance(value, t) and not (k == "integer" and isinstance(value, bool))), "null" if value is None else "number")
        return [f"{here}: expected {kind}, got {given}"]
    out = []
    if kind == "object":
        known = form.get("properties", {})
        out += [f"{here}: `{k}` is missing" for k in form.get("required", []) if k not in value]
        if form.get("additionalProperties") is False:
            out += [f"{here}: unknown field `{str(k)[:60]}`; the fields are {', '.join(known)}" for k in value if k not in known]
        for k in (k for k in known if k in value):
            out += problems(value[k], known[k], f"{at}.{k}" if at else k)
    elif kind == "array":
        if len(value) < form.get("minItems", 0):
            out.append(f"{here}: needs at least {form['minItems']}")
        if len(value) > form.get("maxItems", len(value)):
            out.append(f"{here}: has {len(value)}, at most {form['maxItems']} are allowed: join some, leave none out")
        for n, x in enumerate(value):
            out += problems(x, form.get("items", {}), f"{at}[{n}]")
    elif kind == "string":
        if form.get("minLength") and not value.strip():
            out.append(f"{here}: is empty")
        if len(value) > form.get("maxLength", len(value)):
            out.append(f"{here}: has {len(value)} characters, at most {form['maxLength']} are allowed")
        if "enum" in form and value not in form["enum"]:
            out.append(f"{here}: is one of {', '.join(form['enum'])}")
        if "pattern" in form and not re.search(form["pattern"], value):
            out.append(f"{here}: {value[:40]!r} does not match {form['pattern']}")
    return out


def _once(pairs):
    seen = set()
    for k, _ in pairs:
        if k in seen:                                 # Python would keep the last one and say nothing
            raise Malformed(f"`{k[:60]}` is given twice in the same object")
        seen.add(k)
    return dict(pairs)


def reported(text):
    """What a decision that cannot be read still says against the candidate, looked for in its text: the broken place may be the very
    entry that says it. Its form is no reason to ask again, because the next answer could leave a departure out."""
    found = [quality.printable(text[max(0, m.start() - 700):m.end() + 700]) for m in itertools.islice(AGAINST.finditer(text), 12)]
    if not found and NO_GO.search(text):
        found = ["a NO_GO that could not be read: " + quality.printable(text if len(text) < 2000 else f"{text[:900]} ... {text[-900:]}")]
    return found


def parse(raw, limit=LIMIT):
    """The object in `raw`, or Malformed with the place and the cause."""
    if len(raw) > limit:
        raise Malformed(f"it has {len(raw)} bytes, at most {limit} are read")
    try:
        text = raw.decode()
    except UnicodeDecodeError as e:
        raise Malformed(f"it is not UTF-8 text (byte {e.start})") from None
    if not text.strip():
        raise Malformed("it is empty")
    try:
        value = json.loads(text, object_pairs_hook=_once)
    except json.JSONDecodeError as e:
        cut = e.pos >= len(text.rstrip()) or e.msg.startswith("Unterminated string")
        raise Malformed(f"not valid JSON, line {e.lineno} column {e.colno}: {e.msg}: "
                        f"{text[max(0, e.pos - 80):e.pos]}{HERE}{text[e.pos:e.pos + 40]}\n"
                        + ("It ends before it is complete." if cut else "Often a bracket or brace was closed too early, or not at all, shortly before that place.")) from None
    except Malformed:
        raise
    except RecursionError:
        raise Malformed("it is nested too deeply") from None
    except ValueError as e:
        raise Malformed(f"a number cannot be read: {str(e)[:100]}") from None
    if not isinstance(value, dict):
        raise Malformed("; ".join(problems(value, {"type": "object"})))
    level = [value]
    for _ in range(DEEPEST):
        level = [x for v in level if isinstance(v, (dict, list)) for x in (v.values() if isinstance(v, dict) else v)]
    if level:                                         # what is kept has to be written again, and that gives up sooner than reading
        raise Malformed("it is nested too deeply")
    try:
        json.dumps(value, ensure_ascii=False).encode()
    except UnicodeEncodeError:
        raise Malformed("a text holds half a character (a lone \\ud800-\\udfff escape)") from None
    return value


def check(phase, value, research=False, replan=False):
    """The answer, if its form is right. `tdd` beside a contract that has none has only one meaning: it is put inside."""
    if phase == "FINAL":
        return value
    if phase == "PLAN" and isinstance(value.get("tasks"), list) and not research:
        inside = lambda t: (isinstance(t, dict) and "tdd" in t and isinstance(t.get("contract"), dict) and "tdd" not in t["contract"])
        value = {**value, "tasks": [{**{k: v for k, v in t.items() if k != "tdd"}, "contract": {**t["contract"], "tdd": t["tdd"]}} if inside(t) else t
                                    for t in value["tasks"]]}
    form = schema(phase, research, replan=replan)      # a specification's own plan is optional: checked when it is used
    if phase == "PLAN":                               # every task is named, and all that is wrong with it is said at once
        item, form = form["properties"]["tasks"]["items"], {**form, "properties": {"tasks": {"type": "array"}}}
    wrong = problems(value, form)
    if phase == "SPEC" and not wrong and not value.get("questions"):
        wrong = [f"{k}: is needed, with at least one text" for k in ("requirements", "acceptance") if not value.get(k)]
    for n, t in enumerate(value["tasks"]) if phase == "PLAN" and not wrong else ():
        bad = problems(t, item, f"tasks[{n}]")
        if not bad and not research:
            try:
                quality.validate(t["contract"])
            except ValueError as e:
                bad = [f"tasks[{n}]: {e}"]
        wrong += [f"task {str(t['id'])[:20]}: {x}" if isinstance(t, dict) and "id" in t else x for x in bad]
    if wrong:
        raise Malformed("; ".join(wrong[:SHOWN]) + (f"; and {len(wrong) - SHOWN} more" if len(wrong) > SHOWN else ""))
    return value


def read(phase, raw, **kind):
    return check(phase, parse(raw, DECISION_LIMIT if phase == "FINAL" else LIMIT), **kind)


def printed(raw):
    """What `claude -p --output-format json` printed, as an answer: bytes; None when it ended without one; Malformed when the CLI
    itself gave up on the form. https://code.claude.com/docs/en/agent-sdk/structured-outputs#error-handling"""
    try:
        said = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(said, dict):
        return None
    if said.get("subtype") == "error_max_structured_output_retries":
        raise Malformed("; ".join(str(x) for x in said.get("errors") or ["no valid output"])[:1000])
    if said.get("is_error") or said.get("structured_output") is None:
        return None
    try:
        return json.dumps(said["structured_output"]).encode()
    except RecursionError:
        raise Malformed("it is nested too deeply") from None
