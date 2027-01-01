"""Ends well only when the report at $DTE_REPORT shows that at least one test ran and none failed: a command that exits 0 having
tested nothing is not a passed gate."""
import os, sys
import xml.etree.ElementTree as xml

try:
    raw = open(os.environ["DTE_REPORT"], "rb").read(4 << 20)
    root = None if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw else xml.fromstring(raw)
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    tests, skipped, bad = (sum(int(s.get(k, 0)) for s in suites for k in keys) for keys in (["tests"], ["skipped"], ["failures", "errors"]))
except (OSError, KeyError, ValueError, AttributeError, xml.ParseError):
    sys.exit("no readable test report: nothing shows that a test ran")
print(f"{tests - skipped} tests executed, {skipped} skipped, {bad} failing")
sys.exit(bad > 0 or tests - skipped < 1)
