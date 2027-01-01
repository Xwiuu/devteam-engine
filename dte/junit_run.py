#!/usr/bin/env python3
"""Runs the test command of a toolchain whose own report `delivery.read_report` cannot count, and writes one it can to $DTE_REPORT.
usage: junit_run.py go|node COMMAND...     `go test -json` prints one event per line; `node --test` lists its cases outside any suite.
Like every report written beside candidate code, it can be imitated: criteria that matter use a `check`."""
import json, os, subprocess, sys, tempfile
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
    result = lambda c: "fail" if c.find("failure") is not None or c.find("error") is not None else "skip" if c.find("skipped") is not None else "pass"
    # a file without any test is reported as one case named like the file: it ran nothing
    empty = lambda c: c.get("name", "").endswith((".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")) and result(c) == "pass"
    return run.returncode, [(c.get("classname", ""), c.get("name", ""), result(c)) for c in listed if not empty(c)]


def main():
    code, cases = {"go": go, "node": node}[sys.argv[1]](sys.argv[2:])
    tag = {"pass": "", "fail": "<failure/>", "skip": "<skipped/>"}
    body = "".join(f"<testcase classname={quoteattr(g)} name={quoteattr(n)}>{tag[r]}</testcase>" for g, n, r in cases)
    count = lambda kind: sum(r == kind for _, _, r in cases)
    with open(os.environ["DTE_REPORT"], "w") as f:
        f.write(f'<testsuite tests="{len(cases)}" failures="{count("fail")}" skipped="{count("skip")}">{body}</testsuite>')
    sys.exit(code)


if __name__ == "__main__":
    main()
