"""Specification contracts, quality gates and defects. Everything here is judged by the controller: what runs
candidate code is passed in, and nothing the candidate writes is a verdict (see docs/dte-s08/spec.md)."""
import re
import xml.etree.ElementTree as xml

GATES = ("SCOPE", "ACCEPTANCE", "TDD", "QA", "REGRESSION", "REVIEW")
PASS, FAIL, BLOCKED, NOT_APPLICABLE, NOT_RUN = "PASS", "FAIL", "BLOCKED", "NOT_APPLICABLE", "NOT_RUN"
CONTROLLER = "controller"
PROOFS = ("tests", "check", "justification")
KINDS = ("positive", "negative", "boundary")
FIELDS = {"objective", "behaviour", "errors", "non_goals", "strategy", "criteria", "tdd"}
FORGEABLE = "named tests are read from a report written beside candidate code: it can be forged without isolation"


def validate(contract):
    """The contract as given, or ValueError. Only objective and criteria are mandatory."""
    def need(ok, why):
        if not ok:
            raise ValueError(f"contract: {why}")
    need(isinstance(contract, dict) and not set(contract) - FIELDS, f"fields are {sorted(FIELDS)}")
    need(str(contract.get("objective", "")).strip(), "an objective is required")
    criteria = contract.get("criteria")
    need(isinstance(criteria, list) and criteria, "at least one criterion is required")
    seen = set()
    for c in criteria:
        need(isinstance(c, dict) and re.fullmatch(r"[\w-]{1,30}", str(c.get("id", ""))), "every criterion has an id")
        need(c["id"] not in seen, f"criterion {c['id']} is listed twice")
        seen.add(c["id"])
        need(str(c.get("text", "")).strip(), f"{c['id']} needs a text")
        need(c.get("kind", "positive") in KINDS, f"{c['id']}: kind is one of {KINDS}")
        proofs = [p for p in PROOFS if c.get(p)]
        need(len(proofs) == 1, f"{c['id']} needs exactly one of {PROOFS}")
        if "check" in proofs:
            need(isinstance(c["check"], dict) and c["check"].get("run"), f"{c['id']}: a check has a `run` command")
    if (tdd := contract.get("tdd")) is not None:
        need(isinstance(tdd, dict), "tdd is an object")
        for key in ("tests", "changes_tests"):
            need(isinstance(tdd.get(key) or [], list) and all(isinstance(x, str) for x in tdd.get(key) or []), f"tdd.{key} is a list of globs")
        if tdd.get("required"):
            need(tdd.get("tests"), "tdd.required needs `tests`: globs of the test files")
        else:
            need(str(tdd.get("exception", "")).strip(), "tdd that is not required needs an `exception` saying why")
    return contract


def is_document(path):
    """Changes to these alone are not code. Deliberately narrow: .txt and data files count as code."""
    return path.lower().endswith((".md", ".rst", ".adoc")) or path.rsplit("/", 1)[-1] == "LICENSE"


def verifiable(contract):
    """Has this task at least one criterion of its own that something checks? Profile checks (syntax, build) are
    added to every task and say nothing about what this one was asked to do."""
    return any(not c["id"].startswith("P-") and (c.get("check") or c.get("tests"))
               for c in (contract or {}).get("criteria", []))


def cases(report):
    """{name and classname.name: passed?} of the test cases a JUnit report actually lists."""
    out = {}
    for case in xml.fromstring(report).iter("testcase"):
        passed = not any(case.find(tag) is not None for tag in ("failure", "error", "skipped"))
        name, group = case.get("name", ""), case.get("classname", "")
        for key in (name, f"{group}.{name}"):
            out[key] = passed and out.get(key, True)
    return out


SECRETS = re.compile(r"gh[pousr]_[A-Za-z0-9]{36}|github_pat_\w{40,}|sk-ant-[\w-]{20,}|AKIA[0-9A-Z]{16}"
                     r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[baprs]-[\w-]{20,}")
PRIVATE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)


def printable(text):
    """Text an agent may have written, safe for a terminal: one line, no escape sequence, no invisible mark."""
    return "".join(c if c.isprintable() else "\N{MIDDLE DOT}" for c in str(text))


def redact(value):
    """The same text, list or dictionary without anything that looks like a credential."""
    if isinstance(value, str):
        return SECRETS.sub("[REDACTED]", PRIVATE.sub("[REDACTED]", value))
    if isinstance(value, dict):
        return {k: redact(v) for k, v in value.items()}
    return [redact(v) for v in value] if isinstance(value, (list, tuple)) else value


def leaks(patch):
    """Files to which a patch adds something that looks like a credential."""
    found, path, header = set(), "", True
    for line in patch.split("\n"):
        if line.startswith("diff --git "):
            header = True
        elif line.startswith("@@"):
            header = False
        elif header and line.startswith("+++ "):
            path = line[6:]
        elif not header and line.startswith("+") and SECRETS.search(line):
            found.add(path)
    return sorted(found)


ABSENT = re.compile(r"\s*(\w+\.)*(ImportError|ModuleNotFoundError|AttributeError|NameError)\b")


def asserted(report):
    """Tests that failed because of what the code did, not because it does not exist yet."""
    try:
        found = xml.fromstring(report).iter("testcase") if report and b"<!DOCTYPE" not in report and b"<!ENTITY" not in report else ()
    except xml.ParseError:
        return []
    return [c.get("name", "") for c in found if (f := c.find("failure")) is not None and not ABSENT.match(f.get("message") or "")]


def judge(contract, report_cases, run_check):
    """One result per criterion. `run_check(command)` returns (exit code or None, stdout)."""
    results = []
    for c in contract["criteria"]:
        entry = {"id": c["id"], "text": c["text"], "kind": c.get("kind", "positive")}
        if c.get("justification"):
            entry.update(state=NOT_APPLICABLE, how="justification", got=c["justification"])
        elif c.get("tests"):
            bad = [f"{n}: {'failed or skipped' if n in report_cases else 'not in the report'}"
                   for n in c["tests"] if not report_cases.get(n)]
            entry.update(state=FAIL if bad else PASS, how="report", command=" ".join(c["tests"]), got="; ".join(bad))
        else:
            check = c["check"]
            code, out = run_check(check["run"])
            want_out, want_code = check.get("stdout"), check.get("exit", 0)
            ok = code == want_code and (want_out is None or out.strip() == want_out.strip())
            entry.update(state=PASS if ok else FAIL, how="check", command=check["run"],
                         expected=f"exit {want_code}" + ("" if want_out is None else f", stdout {want_out!r}"),
                         got=f"exit {code}, stdout {out.strip()[-200:]!r}")
        results.append(entry)
    return results


def defect(criterion, evidence, severity, verify, scope="the files in the task scope"):
    return {"criterion": criterion, "evidence": evidence[:600], "severity": severity, "scope": scope,
            "verify": verify[:400]}


def criterion_defects(results):
    return [defect(r["id"], f"{r['text']}: expected {r.get('expected', 'these tests to pass')}; got {r['got']}",
                   "major", r.get("command", "")) for r in results if r["state"] == FAIL]


def render(defects):
    return "\n".join(f"- [{d['severity']}] {d['criterion']}: {d['evidence']}\n  fix in: {d['scope']}; "
                     f"verified by: {d['verify']}" for d in defects)


def gate(state, sha, by=CONTROLLER, commands=(), criteria=(), evidence="", defects=(), limits=()):
    return {"state": state, "by": by, "sha": sha, "criteria": list(criteria), "commands": list(commands),
            "evidence": evidence, "defects": list(defects), "limits": list(limits)}


def empty(sha):
    return {name: gate(NOT_RUN, sha) for name in GATES}


def qa(results, sha):
    """The acceptance criteria of the contract, positive, negative and boundary, as evaluated on this commit."""
    if not results:
        return gate(NOT_APPLICABLE, sha, limits=["the task has no specification contract"])
    limits = []
    if not {r["kind"] for r in results} & {"negative", "boundary"}:
        limits.append("no negative or boundary criterion")
    if any(r["how"] == "report" for r in results):
        limits.append(FORGEABLE)
    if unproven := [r["id"] for r in results if r["how"] == "justification"]:
        limits.append(f"no automated check for {', '.join(unproven)}: left to review")
    state = (FAIL if any(r["state"] == FAIL for r in results)
             else PASS if any(r["state"] == PASS for r in results) else NOT_APPLICABLE)
    return gate(state, sha, criteria=results, commands=[r["command"] for r in results if r.get("command")],
                limits=limits)


def blocking(gates, sha):
    """Why this commit may not be integrated: [] only if every gate passed, or does not apply for a stated reason,
    for exactly this commit."""
    out = []
    for name in GATES:
        g = gates.get(name)
        if not g or g["sha"] != sha:
            out.append(f"{name}: no result for {sha[:12]}")
        elif not (g["state"] == PASS or (g["state"] == NOT_APPLICABLE and g["limits"])):
            out.append(f"{name}: {g['state']}")
    return out
