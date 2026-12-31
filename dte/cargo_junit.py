#!/usr/bin/env python3
"""Runs the given `cargo test` command and writes what it printed per test as JUnit XML to $DTE_REPORT (stable cargo
has no such output). The lines can be imitated by printing them: criteria that matter use a `check`."""
import os, re, subprocess, sys
from xml.sax.saxutils import quoteattr

run = subprocess.run(sys.argv[1:], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
print(run.stdout[-4000:])
found = re.findall(r"^test (\S+) \.\.\. (ok|FAILED|ignored)", run.stdout, re.M)
body = "".join(f"<testcase name={quoteattr(name)}>" + {"ok": "", "FAILED": "<failure/>", "ignored": "<skipped/>"}[result]
               + "</testcase>" for name, result in found)
count = lambda word: sum(result == word for _, result in found)
with open(os.environ["DTE_REPORT"], "w") as f:
    f.write(f'<testsuite tests="{len(found)}" failures="{count("FAILED")}" skipped="{count("ignored")}">{body}</testsuite>')
sys.exit(run.returncode)
