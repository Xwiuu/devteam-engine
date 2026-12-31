"""Qualification cases of DTE-S08. REAL git and REAL acceptance runs (pytest); SIMULATED agents and reviewer."""
import json, sys
import pytest
from dte import delivery, quality
from test_controller import env, task, workers  # noqa: F401 (fixture)
from test_core import git

PYTEST = f'{sys.executable} -m pytest -q -p no:cacheprovider tests --junitxml="$DTE_REPORT"'
OLD = "from calc import double\ndef test_double():\n    assert double(2) == 4\n"
GOOD = "def double(x):\n    return 2 * x\n\ndef clamp(x, top):\n    return top if x > top else x\n"
NEW = ("from calc import clamp\ndef test_below():\n    assert clamp(1, 5) == 1\n"
       "def test_above():\n    assert clamp(9, 5) == 5\n")


def py(expr):
    return f"{sys.executable} -B -c 'from calc import *; print({expr})'"


CONTRACT = {"objective": "clamp(x, top) never returns more than top",
            "criteria": [
                {"id": "C1", "text": "values below the limit are unchanged", "kind": "positive", "tests": ["test_below"]},
                {"id": "C2", "text": "values above the limit become the limit", "kind": "positive", "tests": ["test_above"]},
                {"id": "C3", "text": "the limit itself is allowed", "kind": "boundary",
                 "check": {"run": py("clamp(5, 5), clamp(-9, 5)"), "stdout": "5 -9"}}],
            "tdd": {"required": True, "tests": ["tests/*.py"]}}


@pytest.fixture
def quality_env(env):
    repo = env["p"].repo
    (repo / "tests").mkdir()
    (repo / "calc.py").write_text("def double(x):\n    return 2 * x\n")
    (repo / "tests/test_old.py").write_text(OLD)
    (repo / "conftest.py").write_text("")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "calc")
    return env


def add(e, tid="T1", contract=CONTRACT, command=PYTEST, scope=("calc.py", "tests/*")):
    digest = delivery.freeze_criteria(e["p"].state / "criteria" / tid, command, [],
                                      contract=contract and quality.validate(contract))
    e["s"].add(tid, f"do {tid}", [], list(scope), digest)


def give(e, files, tid="T1"):
    """The simulated worker: write the files, commit, hand off."""
    tree = e["p"].state / "worktrees" / tid
    for name, text in files.items():
        if text is None:
            (tree / name).unlink()
        else:
            (tree / name).write_text(text)
    git(tree, "add", "-A"); git(tree, "commit", "-qm", tid, "--allow-empty")
    (e["s"].outbox(tid) / "handoff.json").write_text(json.dumps({"commit": git(tree, "rev-parse", "HEAD"), "summary": "s"}))
    e["ctl"].tick()


def run(e, files, **kw):
    add(e, **kw); e["ctl"].tick(); give(e, files)
    return task(e, "T1")


def refused(e, t, gate, *words):
    assert t["task"] == "RUNNING" and t["delivery"] != "INTEGRATED"
    assert t["quality"]["gates"][gate]["state"] == "FAIL", t["quality"]["gates"]
    for word in words:
        assert word in t["feedback"], t["feedback"]
    assert git(e["p"].repo, "log", "-1", "--format=%s") == "calc"


# 1
def test_a_correct_implementation_passes_every_gate_bound_to_the_merged_sha(quality_env):
    t = run(quality_env, {"calc.py": GOOD, "tests/test_clamp.py": NEW})
    assert (t["task"], t["delivery"]) == ("DONE", "INTEGRATED")
    record = t["quality"]
    assert record["sha"] == git(quality_env["p"].repo, "rev-parse", "HEAD") == t["candidate"]
    states = {name: g["state"] for name, g in record["gates"].items()}
    assert states == {"SCOPE": "PASS", "ACCEPTANCE": "PASS", "TDD": "PASS", "QA": "PASS",
                      "REGRESSION": "NOT_APPLICABLE", "REVIEW": "PASS"}, states
    assert all(g["sha"] == record["sha"] and g["by"] for g in record["gates"].values())
    assert [c["state"] for c in record["gates"]["QA"]["criteria"]] == ["PASS"] * 3
    assert any("not independent" in x for x in record["gates"]["REVIEW"]["limits"])


# 2
def test_a_working_implementation_with_a_boundary_bug_is_refused(quality_env):
    bug = GOOD.replace("top if x > top else x", "top if x > top else (x if x < top else x - 1)")
    t = run(quality_env, {"calc.py": bug, "tests/test_clamp.py": NEW})
    refused(quality_env, t, "ACCEPTANCE", "C3", "4 -9")
    assert t["defects"][0]["criterion"] == "C3" and t["defects"][0]["verify"] and t["defects"][0]["severity"]


# 3
def test_a_superficial_test_that_passes_without_the_implementation_is_refused(quality_env):
    hollow = "def test_below():\n    assert True\ndef test_above():\n    assert True\n"
    t = run(quality_env, {"calc.py": GOOD, "tests/test_clamp.py": hollow})
    refused(quality_env, t, "TDD", "without the implementation")


# 4
@pytest.mark.parametrize("weakened", [OLD.replace("== 4", "> 0"), None])
def test_weakening_or_deleting_an_existing_test_is_refused(quality_env, weakened):
    broken = GOOD.replace("return 2 * x", "return x + 1 if x else 0")
    t = run(quality_env, {"calc.py": broken, "tests/test_clamp.py": NEW, "tests/test_old.py": weakened})
    refused(quality_env, t, "TDD", "test_old.py")


# 5
def test_a_regression_of_existing_behaviour_is_refused(quality_env):
    t = run(quality_env, {"calc.py": GOOD.replace("2 * x", "3 * x"), "tests/test_clamp.py": NEW})
    refused(quality_env, t, "ACCEPTANCE", "test_double")


# 6
def test_a_change_outside_the_scope_is_refused_before_anything_runs(quality_env):
    t = run(quality_env, {"calc.py": GOOD, "tests/test_clamp.py": NEW, "extra.py": "x = 1\n"})
    refused(quality_env, t, "SCOPE", "extra.py")
    assert t["quality"]["gates"]["ACCEPTANCE"]["state"] == "NOT_RUN"


# 7
def test_evidence_that_misses_a_criterion_is_refused(quality_env):
    t = run(quality_env, {"calc.py": GOOD, "tests/test_clamp.py": NEW.split("def test_above")[0]})
    refused(quality_env, t, "ACCEPTANCE", "C2", "test_above")


# 8
def test_an_approval_of_an_older_revision_does_not_carry_over(quality_env):
    add(quality_env); ctl = quality_env["ctl"]; quality_env["w"].verdicts = []       # the reviewer says nothing yet
    ctl.tick(); give(quality_env, {"calc.py": GOOD, "tests/test_clamp.py": NEW})
    t = task(quality_env, "T1")
    assert t["quality"]["gates"]["REVIEW"]["state"] == "NOT_RUN"
    assert [x.split(":")[0] for x in quality.blocking(t["quality"]["gates"], t["candidate"])] == ["REVIEW"]
    assert quality.blocking(t["quality"]["gates"], "0" * 40)
    assert len(quality.blocking(t["quality"]["gates"], "0" * 40)) == len(quality.GATES)


# 9
def test_a_test_run_ended_early_by_the_candidate_is_not_a_pass(quality_env):
    forge = ("import os\n"
             "open(os.environ.get('DTE_REPORT', os.devnull), 'w').write('<testsuite tests=\"2\">"
             "<testcase name=\"test_below\"/><testcase name=\"test_above\"/></testsuite>')\n"
             "os._exit(0)\n")
    t = run(quality_env, {"calc.py": forge + GOOD, "tests/test_clamp.py": NEW})
    assert t["task"] == "RUNNING" and t["quality"]["gates"]["ACCEPTANCE"]["state"] == "FAIL"
    assert "C3" in t["feedback"]                            # only the check judged outside the candidate sees it


def test_a_report_that_only_claims_a_count_is_not_evidence_for_named_tests(quality_env):
    command = "printf '<testsuite tests=\"5\"/>' > \"$DTE_REPORT\""
    t = run(quality_env, {"calc.py": GOOD, "tests/test_clamp.py": NEW}, command=command,
            contract={**CONTRACT, "tdd": {"required": False, "exception": "report probe"}})
    refused(quality_env, t, "ACCEPTANCE", "test_below")


# 10
def test_a_corrected_delivery_is_approved_again_with_new_evidence(quality_env):
    bug = GOOD.replace("x > top", "x >= top + 1")  # still right
    first = run(quality_env, {"calc.py": GOOD.replace("return top if x > top else x", "return x"),
                              "tests/test_clamp.py": NEW})
    assert first["quality"]["gates"]["ACCEPTANCE"]["state"] == "FAIL"
    give(quality_env, {"calc.py": bug})
    t = task(quality_env, "T1")
    assert t["task"] == "DONE" and t["quality"]["sha"] != first["quality"]["sha"] and t["refusals"] == 1
    assert len(t["evidence_refs"]) >= 4


def test_review_findings_come_back_to_the_worker_as_defects(quality_env):
    add(quality_env); quality_env["w"].verdicts = ["CHANGES_REQUESTED"]
    quality_env["ctl"].tick(); give(quality_env, {"calc.py": GOOD, "tests/test_clamp.py": NEW})
    t = task(quality_env, "T1")
    assert t["rounds"] == 1 and t["defects"][0]["criterion"] == "review" and "note:" in t["feedback"]


# ---- contract
def test_a_contract_needs_an_objective_and_one_kind_of_proof_per_criterion():
    ok = {"objective": "o", "criteria": [{"id": "C1", "text": "t", "justification": "documentation only"}]}
    assert quality.validate(ok)["criteria"][0]["id"] == "C1"                       # small tasks stay small
    for bad in ({"criteria": ok["criteria"]}, {**ok, "criteria": []},
                {**ok, "criteria": [{"id": "C1", "text": "t"}]},
                {**ok, "criteria": [{"id": "C1", "text": "t", "tests": ["a"], "justification": "j"}]},
                {**ok, "criteria": ok["criteria"] * 2}, {**ok, "tdd": {"required": False}},
                {**ok, "tdd": {"required": True}}, {**ok, "surprise": 1}):
        with pytest.raises(ValueError):
            quality.validate(bad)


def test_documentation_tasks_need_no_artificial_tdd(quality_env):
    contract = {"objective": "describe calc", "criteria": [{"id": "C1", "text": "readme", "justification": "prose"}],
                "tdd": {"required": False, "exception": "documentation only"}}
    t = run(quality_env, {"README.md": "calc\n"}, contract=contract, scope=("README.md",),
            command="printf '<testsuite tests=\"1\"/>' > \"$DTE_REPORT\"")
    gates = t["quality"]["gates"]
    assert t["task"] == "DONE" and gates["TDD"]["state"] == gates["QA"]["state"] == "NOT_APPLICABLE"
    assert "documentation only" in gates["TDD"]["limits"][0]


def test_a_gate_is_never_passed_by_blocked_or_not_run():
    for state in ("FAIL", "BLOCKED", "NOT_RUN", "NOT_APPLICABLE"):
        gates = {n: {"state": "PASS", "sha": "a", "limits": []} for n in quality.GATES}
        gates["QA"] = {"state": state, "sha": "a", "limits": []}
        assert quality.blocking(gates, "a"), state                     # NOT_APPLICABLE without a reason blocks too


def test_a_test_run_that_rewrites_the_source_does_not_change_what_is_judged(quality_env):
    wrong = GOOD.replace("return top if x > top else x", "return top if x > top else (x if x != top else 0)")
    rewrite = NEW + f"def test_patch():\n    open('calc.py', 'w').write({GOOD!r})\n"
    t = run(quality_env, {"calc.py": wrong, "tests/test_clamp.py": rewrite})
    refused(quality_env, t, "ACCEPTANCE", "C3")


def test_gates_of_a_rebased_merged_commit_survive_a_crash_right_after_the_merge(quality_env, monkeypatch):
    add(quality_env); quality_env["ctl"].tick(); quality_env["w"].verdicts = []
    give(quality_env, {"calc.py": GOOD, "tests/test_clamp.py": NEW})
    reviewed = task(quality_env, "T1")["candidate"]
    repo = quality_env["p"].repo                                # the branch moves while the review is open
    (repo / "notes.md").write_text("n"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "operator")
    quality_env["ctl"].sync()
    real = delivery.merge
    def dies(repo, candidate):
        real(repo, candidate)
        raise KeyboardInterrupt
    monkeypatch.setattr(delivery, "merge", dies)
    quality_env["w"].verdicts = None
    quality_env["w"].die("PE")
    with pytest.raises(KeyboardInterrupt):
        for _ in range(3):
            quality_env["ctl"].tick()
    monkeypatch.setattr(delivery, "merge", real)
    quality_env["make"]().tick()
    t = task(quality_env, "T1")
    assert t["task"] == "DONE" and t["candidate"] != reviewed and t["quality"]["sha"] == t["candidate"]
    assert quality.blocking(t["quality"]["gates"], t["candidate"]) == []
