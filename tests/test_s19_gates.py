"""S19: more eyes where the risk is, and no PASS that was not earned. REAL git and pytest; agents SIMULATED."""
import json, subprocess, sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from dte import delivery, mission, modes, profiles, quality, review
from test_controller import env  # noqa: F401  (fixture)
from test_core import git
from test_s08_quality import CONTRACT, GOOD, NEW, OLD, PYTEST, quality_env, run  # noqa: F401  (fixture)
from test_s11_mission import SPEC, step, team  # noqa: F401  (fixture)
from test_s16_planning import drive, plans, started
from test_s17_modes import SMALL, asked, resubmit

LOW, HIGH = {"complexity": "low", "risk": "low"}, {"complexity": "low", "risk": "high"}


def reviews(t):
    return len(t["w"].asked)


@pytest.mark.parametrize("mode,said,changed,allowed,waived", [
    ("ELASTIC", LOW, ["README.md"], [], True), ("PAIR", LOW, ["a.py"], [], False), ("SOLO", LOW, ["a.py"], [], True),
    ("SOLO", HIGH, ["a.py"], [], False), ("SOLO", LOW, ["src/auth.py"], [], False), ("ELASTIC", HIGH, ["README.md"], [], False),
    ("SOLO", LOW, ["a.py", "tests/t.py"], ["tests/t.py"], False), ("MISSION_CRITICAL", LOW, ["README.md"], [], False),
    ("PAIR", LOW, ["README.md", "a.py"], [], False), ("ELASTIC", LOW, [], [], False)])
def test_who_reads_a_delivery_depends_on_its_risk(mode, said, changed, allowed, waived):
    assert bool(modes.review_waiver(mode, said, changed, allowed)) == waived


def test_solo_is_read_once_by_the_final_decision_which_is_told_so(team):
    team["w"].script["spec.json"] = [{**SMALL, "tasks": [step("a")]}]
    m = drive(team)
    gate = team["s"].load()["tasks"]["M1-a"]["quality"]["gates"]["REVIEW"]
    assert m["phase"] == "DONE" and reviews(team) == 0 and asked(team) == ["CTO:spec.json", "CTO:decision.json"]
    assert gate["state"] == "NOT_APPLICABLE" and gate["limits"] and gate["by"] == "controller"
    assert "NOBODY ELSE HAS READ M1-a" in team["w"].prompts[-1][2]


def test_a_risky_mission_keeps_its_reviews_and_the_owner_may_be_the_reviewer(team):
    team["w"].script["spec.json"] = [{**SMALL, "risk": "high"}]
    team["w"].script["plan.json"] = [{"tasks": [step("a")]}]
    m = drive(team)
    assert m["phase"] == "DONE" and reviews(team) == 1 and "NOBODY ELSE" not in team["w"].prompts[-1][2]


def test_an_operator_who_reviews_is_never_skipped(team):
    team["w"].script["spec.json"] = [{**SMALL, "tasks": [step("a")]}]
    team["ctl"].reviewer = "operator"
    m = drive(team, 12)
    assert m["phase"] == "EXECUTING" and team["s"].load()["tasks"]["M1-a"]["review"] == "PENDING"


@pytest.mark.parametrize("said", [[], [{"item": 1, "met": "true", "evidence": "x"}], [{"item": 1, "met": True, "evidence": None}], [{"item": 1, "met": True, "evidence": " "}],
                                  [{"item": 2, "met": True, "evidence": "x"}], "all"])
def test_a_go_without_evidence_for_every_acceptance_item_is_not_a_go(team, said):
    team["w"].script["decision.json"] = [{"decision": "GO", "note": "fine", "acceptance": said}] * 2
    m = drive(team)
    assert m["phase"] == "BLOCKED" and ("[1]" in m["why"] or "list of objects" in m["why"]) and not m.get("decision")
    assert "\n1. files exist" in team["w"].prompts[-1][2]


def test_a_critical_mission_does_not_accept_code_without_tdd(team):
    resubmit(team, "MISSION_CRITICAL")
    tested = {**step("a"), "scope": ["a.txt", "test_a.py"]}
    tested["contract"]["tdd"] = {"required": True, "tests": ["test_a.py"]}
    team["w"].script["plan.json"] = [{"tasks": [step("a")]}, {"tasks": [tested, {**step("d"), "scope": ["d.md"], "contract": {
        "objective": "d", "criteria": [{"id": "C1", "text": "t", "check": {"run": "test -f d.md"}}]}}]}]
    started(team)
    m = mission.load(team["p"].state)
    assert "this mission is critical" in plans(team)[1] and m["phase"] == "EXECUTING" and m["mode"] == "MISSION_CRITICAL"


def test_accepting_with_a_serious_defect_is_not_a_verdict(tmp_path):
    v = {"sha": "a" * 40, "decision": "ACCEPTED", "note": "ok", "defects": [
        {"criterion": "C1", "severity": "major", "evidence": "e", "verify": "v"}]}
    assert review.parse(json.dumps(v)) is None
    v["defects"][0]["severity"] = "minor"
    assert review.parse(json.dumps(v))["decision"] == "ACCEPTED"
    out = subprocess.run([sys.executable, "-m", "dte", "verdict", str(tmp_path), "--sha", "a" * 40, "--decision", "ACCEPTED",
                          "--note", "ok", "--defect", "C1|blocker|e|v"], capture_output=True, text=True, cwd=Path(__file__).parents[1])
    assert out.returncode == 1 and "contradicts" in out.stderr and not list(tmp_path.iterdir())


def test_a_narrow_contract_does_not_unprotect_the_other_tests(quality_env):
    """The plan names only its own new test; the worker also weakens an old one."""
    profile = profiles.builtin("python")
    contract = {**CONTRACT, "tdd": {"required": True, "tests": ["tests/test_new.py"], "guard": ["nothing"]}}
    contract = profiles.apply(profile, None, "x", contract)[2]
    assert contract["tdd"]["guard"] == profile["tests"]
    contract["criteria"] = CONTRACT["criteria"]
    t = run(quality_env, {"calc.py": GOOD.replace("2 * x", "3 * x"), "tests/test_new.py": NEW,
                          "tests/test_old.py": OLD.replace("== 4", "== 6")}, contract=contract)
    assert t["delivery"] != "VERIFIED" and "tests/test_old.py" in t["feedback"], t


def test_a_test_the_plan_allows_to_change_is_named_to_whoever_reads(quality_env):
    contract = {**CONTRACT, "tdd": {**CONTRACT["tdd"], "changes_tests": ["tests/test_old.py"]}}
    t = run(quality_env, {"calc.py": GOOD.replace("2 * x", "3 * x"), "tests/test_new.py": NEW,
                          "tests/test_old.py": OLD.replace("== 4", "== 6")}, contract=contract)
    assert any("tests/test_old.py: read them" in x for x in t["quality"]["gates"]["TDD"]["limits"]), t
    asked_ = quality_env["w"].asked[0]
    assert "What the automatic gates did not prove" in asked_ and "tests/test_old.py: read them" in asked_


def test_red_says_whether_a_test_asserted_or_the_code_was_just_missing(quality_env):
    t = run(quality_env, {"calc.py": GOOD, "tests/test_new.py": NEW})
    assert any("only the absence of the new code" in x for x in t["quality"]["gates"]["TDD"]["limits"])
    report = lambda message: f'<testsuite><testcase name="t"><failure message="{message}"/></testcase></testsuite>'.encode()
    assert quality.asserted(report("assert 4 == 6")) == ["t"] and quality.asserted(report("AssertionError: x")) == ["t"]
    for absent in ("ImportError: cannot import", "AttributeError: module", "NameError: name"):
        assert quality.asserted(report(absent)) == []
    assert quality.asserted(b"") == quality.asserted(b"<broken") == []


def test_red_by_assertion_is_recorded_as_such(quality_env):
    contract = {"objective": "o", "criteria": [{"id": "C1", "text": "t", "check": {"run": "grep -q 3 calc.py"}}],
                "tdd": {"required": True, "tests": ["tests/test_new.py"]}}
    t = run(quality_env, {"calc.py": "def double(x):\n    return 2 * x + 0 * 3 if x else 3\n",
                          "tests/test_new.py": "from calc import double\ndef test_zero():\n    assert double(0) == 3\n"}, contract=contract)
    gate = t["quality"]["gates"]["TDD"]
    assert "by assertion: test_zero" in gate["evidence"] and gate["limits"] == [], gate


def test_evidence_is_reused_only_exactly_as_it_was_and_under_the_same_policy():
    cache = {}
    delivery.remember(cache, "k", {"tests": 1})
    assert delivery.recall(cache, "k") == {"tests": 1}
    cache["other"] = cache["k"]
    assert delivery.recall(cache, "other") is None                         # moved to another key
    cache["k"]["value"]["tests"] = 9
    assert delivery.recall(cache, "k") is None and delivery.recall({"k": {"tests": 1}}, "k") is None
    for n in range(delivery.CACHE_ENTRIES + 5):
        delivery.remember(cache, str(n), {})
    assert len(cache) == delivery.CACHE_ENTRIES and "k" not in cache
    wrap = lambda **policy: SimpleNamespace(policy=policy)
    assert delivery.environment(wrap(check_network=False)) != delivery.environment(wrap(check_network=True))
    assert delivery.environment(wrap(api_max_usd=1)) == delivery.environment(wrap(api_max_usd=2))


def test_the_same_change_on_the_same_base_does_not_repeat_its_tdd_runs(quality_env, monkeypatch):
    real, runs = delivery._tdd, []
    monkeypatch.setattr(delivery, "_tdd", lambda *a: runs.append(1) or real(*a))
    t = run(quality_env, {"calc.py": GOOD, "tests/test_new.py": NEW})
    for _ in range(3):
        quality_env["ctl"].tick()
    done = quality_env["s"].load()["tasks"]["T1"]
    assert done["delivery"] == "INTEGRATED" and done["quality"]["gates"]["TDD"]["state"] == "PASS" and len(runs) == 1
