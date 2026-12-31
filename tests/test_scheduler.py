"""Pure scheduling rules."""
import pytest
from dte import scheduler


def t(deps=(), scope=None, task="PENDING", delivery="NONE", priority=0, tid=""):
    return {"deps": list(deps), "scope": scope or [f"{tid}/*"], "task": task, "delivery": delivery,
            "priority": priority, "review": ""}


def graph(**spec):
    return {k: t(tid=k, **v) for k, v in spec.items()}


SIX = dict(T1={}, T2={}, T3={}, T4={"deps": ["T1", "T2"]}, T5={"deps": ["T3"]}, T6={"deps": ["T4", "T5"]})


def test_waves_follow_the_dependencies():
    tasks, waves = graph(**SIX), []
    while (ready := scheduler.ready(tasks)[0]):
        waves.append(sorted(ready))
        for tid in ready:
            tasks[tid]["task"] = "DONE"
    assert waves == [["T1", "T2", "T3"], ["T4", "T5"], ["T6"]]


def test_missing_dependencies_and_cycles_are_blocked_with_a_reason():
    tasks = graph(A={"deps": ["B"]}, B={"deps": ["A"]}, C={"deps": ["ZZ"]}, D={"deps": ["A"]}, E={})
    ready, blocked = scheduler.ready(tasks)
    assert ready == ["E"] and "cycle" in blocked["A"] and "cycle" in blocked["B"] and "ZZ" in blocked["C"]
    assert "D" in blocked and scheduler.problems(tasks).keys() == {"A", "B", "C", "D"}


def test_overlapping_scopes_never_run_together_even_while_in_review():
    tasks = graph(A={"scope": ["src/*.py"]}, B={"scope": ["src/a*"]}, C={"scope": ["doc/*"]})
    ready, blocked = scheduler.ready(tasks)
    assert ready == ["A", "C"] and "scope" in blocked["B"]
    tasks["A"].update(task="RUNNING", delivery="VERIFIED")
    assert scheduler.ready(tasks)[0] == ["C"]
    tasks["A"].update(task="DONE")
    assert scheduler.ready(tasks)[0] == ["B", "C"]


@pytest.mark.parametrize("a,b,yes", [
    ("src/*.py", "src/a*", True), ("a/*", "b/*", False), ("*.py", "docs/readme.md", False), ("x?z", "xyz", True),
    ("shop/slug.py", "shop/slug.py", True), ("shop/*", "tests/test_*.py", False), ("*", "anything", True),
    ("src/[ab].py", "src/a.py", True), ("ab", "a", False),
])
def test_glob_overlap(a, b, yes):
    assert scheduler.overlap(a, b) is yes and scheduler.overlap(b, a) is yes


def test_priority_then_the_task_that_unblocks_most():
    tasks = graph(leaf={}, root={}, mid={"deps": ["root"]}, top={"deps": ["mid"]}, urgent={"priority": 5})
    assert scheduler.ready(tasks)[0] == ["urgent", "root", "leaf"]


def test_only_working_workers_use_capacity():
    tasks = graph(A={"task": "RUNNING"}, B={"task": "RUNNING", "delivery": "VERIFIED"}, C={})
    assert scheduler.working(tasks) == ["A"]
