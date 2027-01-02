#!/usr/bin/env python3
"""Runs the test command of a toolchain whose own report `delivery.read_report` cannot count, and writes one it can to $DTE_REPORT.
usage: junit_run.py go|node|jest|dart COMMAND...     `go test -json` prints one event per line; `node --test` lists its cases outside any suite;
       junit_run.py files GLOB COMMAND...    Maven and Gradle write one report for each class, in folders of their own;
       junit_run.py merge N                  $DTE_REPORT.0 to N-1, of the parts of one project, become $DTE_REPORT.
Like every report written beside candidate code, it can be imitated: criteria that matter use a `check`."""
import glob, json, os, subprocess, sys, tempfile
import xml.etree.ElementTree as xml
from xml.sax.saxutils import quoteattr


def go(command):
    run = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                         env={"GOFLAGS": "-mod=mod", "GOTOOLCHAIN": "local", **os.environ})
    last, shown = {}, []
    for line in run.stdout.splitlines():
        try:
            e = json.loads(line)
            action, name, package = e.get("Action"), e.get("Test"), e.get("Package", "")
        except (ValueError, AttributeError):
            shown.append(line)
            continue
        shown.append(str(e.get("Output", "")).rstrip("\n"))
        if name and action in ("pass", "fail", "skip"):
            last[package, name] = action
    print("\n".join(x for x in shown if x)[-4000:])
    return run.returncode, [(package, name, result) for (package, name), result in last.items()]


def result(case):
    return "fail" if case.find("failure") is not None or case.find("error") is not None else "skip" if case.find("skipped") is not None else "pass"


def read(path):
    """The cases of one JUnit report; None when there is none that can be read."""
    try:
        raw = open(path, "rb").read(16 << 20)
        found = None if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw else xml.fromstring(raw).iter("testcase")
        return None if found is None else [(c.get("classname", ""), c.get("name", ""), result(c)) for c in found]
    except (OSError, xml.ParseError):
        return None


def told(command, **more):
    run = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", **more)
    return run.returncode, run.stdout


def files(command):
    """Only reports this very run wrote count: whatever lay there before goes first."""
    pattern, *command = command
    found = lambda: [f for f in glob.glob(pattern, recursive=True, include_hidden=True) if os.path.isfile(f) and not os.path.islink(f)]
    for old in found():
        os.unlink(old)
    code, said = told(command)
    print(said[-4000:])
    each = [read(f) for f in sorted(found())]
    return code or (1 if None in each else 0), [c for cases in each for c in cases or ()]


def jest(command):
    with tempfile.TemporaryDirectory() as own:
        path = os.path.join(own, "report.json")
        code, said = told([*command, "--ci", "--json", f"--outputFile={path}"], env={"CI": "1", **os.environ})
        print(said[-4000:])
        try:
            suites = json.load(open(path))["testResults"]
        except (OSError, ValueError, KeyError):
            return code or 1, []
    word = {"passed": "pass", "failed": "fail"}
    cases = [(os.path.relpath(s["name"]), a.get("fullName") or a["title"], word.get(a["status"], "skip")) for s in suites for a in s["assertionResults"]]
    return code, cases + [(os.path.relpath(s["name"]), "the file itself", "fail") for s in suites if s["status"] == "failed" and not s["assertionResults"]]


def dart(command):
    """https://github.com/dart-lang/test/blob/master/pkgs/test/doc/json_reporter.md, the same lines for `dart` and `flutter`."""
    run = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    suites, tests, cases, shown = {}, {}, [], []
    for line in run.stdout.splitlines():
        try:
            e = json.loads(line)
            kind = e["type"]
        except (ValueError, KeyError, TypeError):
            shown.append(line)
            continue
        if kind == "suite":
            suites[e["suite"]["id"]] = e["suite"].get("path") or ""
        elif kind == "testStart":
            tests[e["test"]["id"]] = (os.path.relpath(suites.get(e["test"].get("suiteID")) or "."), e["test"]["name"])
        elif kind in ("error", "print"):
            shown.append(str(e.get("error") or e.get("message")))
        elif kind == "testDone" and not (e.get("hidden") and e["result"] == "success"):
            cases.append((*tests.get(e["testID"], ("", "?")), "skip" if e.get("skipped") else "pass" if e["result"] == "success" else "fail"))
    print("\n".join(shown)[-4000:])
    return run.returncode, cases


def merge(command):
    """A part that ran no test may have written nothing; whether anything failed is known by its exit code."""
    return 0, [c for n in range(int(command[0])) for c in read(f"{os.environ['DTE_REPORT']}.{n}") or ()]


def node(command):
    with tempfile.TemporaryDirectory() as own:
        path = os.path.join(own, "report.xml")
        at = command.index("--test") + 1
        run = subprocess.run([*command[:at], "--test-reporter=spec", "--test-reporter-destination=stdout", "--test-reporter=junit",
                              f"--test-reporter-destination={path}", *command[at:]], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        print(run.stdout[-4000:])
        try:
            listed = list(xml.parse(path).getroot().iter("testcase"))
        except (OSError, xml.ParseError):
            listed = []
    # a file without any test is reported as one case named like the file: it ran nothing
    empty = lambda c: c.get("name", "").endswith((".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")) and result(c) == "pass"
    return run.returncode, [(c.get("classname", ""), c.get("name", ""), result(c)) for c in listed if not empty(c)]


def main():
    code, cases = {"go": go, "node": node, "jest": jest, "dart": dart, "files": files, "merge": merge}[sys.argv[1]](sys.argv[2:])
    tag = {"pass": "", "fail": "<failure/>", "skip": "<skipped/>"}
    body = "".join(f"<testcase classname={quoteattr(g)} name={quoteattr(n)}>{tag[r]}</testcase>" for g, n, r in cases)
    count = lambda kind: sum(r == kind for _, _, r in cases)
    with open(os.environ["DTE_REPORT"], "w") as f:
        f.write(f'<testsuite tests="{len(cases)}" failures="{count("fail")}" skipped="{count("skip")}">{body}</testsuite>')
    sys.exit(code)


if __name__ == "__main__":
    main()
