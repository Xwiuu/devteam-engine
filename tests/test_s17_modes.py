"""S17: a mission gets the smallest team that can do it, and a larger one when that did not work (agents SIMULATED)."""
import pytest

from dte import mission, modes
from test_s11_mission import SPEC, step, team  # noqa: F401  (fixture)
from test_s16_planning import blocked, drive, plans, started

SMALL = {**SPEC, "complexity": "low", "risk": "low"}


def items(*specs):
    return [{"id": i, "scope": [s], "deps": list(d)} for i, s, d in specs]


def asked(t):
    return [f"{unit}:{name}" for unit, name, _ in t["w"].prompts]


def most_workers(t, ticks=60):
    seen = 0
    real = t["ctl"].dispatch
    def counting():
        nonlocal seen
        real()
        seen = max(seen, sum(n.startswith("w-") for n in t["w"].open_panes))
    t["ctl"].dispatch = counting
    return drive(t, ticks), seen


def resubmit(t, mode):
    m = mission.load(t["p"].state); m["asked_mode"] = mode; mission.save(t["p"].state, m)


@pytest.mark.parametrize("said,plan,mode", [
    ({"complexity": "low", "risk": "low"}, items(("a", "a.py", ())), "SOLO"),
    ({"complexity": "high", "risk": "low"}, items(("a", "a.py", ())), "PAIR"),
    ({"complexity": "low", "risk": "high"}, items(("a", "a.py", ())), "PAIR"),
    ({"complexity": "low", "risk": "low"}, items(("a", "src/auth.py", ())), "PAIR"),
    ({}, items(("a", "a", ()), ("b", "b", ()), ("c", "c", ("a", "b"))), "PAIR"),
    ({}, items(("a", "x", ()), ("b", "x", ()), ("c", "x", ())), "PAIR"),
    ({}, items(("a", "a", ()), ("b", "b", ()), ("c", "c", ())), "ELASTIC"),
    ({"risk": "critical"}, items(("a", "a.py", ())), "MISSION_CRITICAL"),
    ({"risk": "none at all", "complexity": 7}, items(("a", "a.py", ())), "SOLO")])
def test_the_mode_follows_complexity_risk_and_dependencies(said, plan, mode):
    assert modes.choose(modes.assessment(said), plan)[0] == mode


def test_sensitive_paths_are_recognised_without_catching_lookalikes():
    for path in ("src/auth.py", "auth/x.py", "src/authorization.rs", "db/migrations/1.sql", ".github/workflows/ci.yml", "lib/user_password.rs", "Dockerfile"):
        assert modes.sensitive([path]), path
    for path in ("author.py", "src/tokenizer.py", "docs/a.md", "src/radar.rs", "sessions_report.py"):
        assert not modes.sensitive([path]), path


def test_a_new_plan_never_shrinks_the_team_and_leaves_solo():
    assert modes.raised("", "SOLO") == "SOLO" and modes.raised("SOLO", "SOLO") == "PAIR"
    assert modes.raised("ELASTIC", "SOLO") == "ELASTIC" and modes.raised("PAIR", "MISSION_CRITICAL") == "MISSION_CRITICAL"


def test_a_small_mission_is_planned_by_the_cto_and_done_by_one_worker(team):
    team["w"].script["spec.json"] = [{**SMALL, "tasks": [step("a")]}]
    m, most = most_workers(team)
    assert m["phase"] == "DONE" and m["mode"] == "SOLO" and most == 1
    assert "PE:plan.json" not in asked(team) and m["tasks"] == ["M1-a"]
    assert "mode: SOLO" in mission.report(team["p"], team["s"].load()["tasks"])


@pytest.mark.parametrize("own", [
    [{**step("a"), "scope": ["../x"]}], [step("a"), step("b")], "nonsense",
    [{**step("a"), "contract": {"objective": "o", "criteria": [{"id": "C1", "text": "t", "check": {"run": "true"}}]}}],
    [{**step("a"), "scope": ["src/auth.py"]}]])
def test_a_cto_plan_that_does_not_hold_goes_to_the_pe_and_creates_nothing(team, own):
    team["w"].script["spec.json"] = [{**SMALL, "tasks": own}]
    team["w"].script["plan.json"] = [{"tasks": [step("z")]}]
    m = drive(team)
    assert m["phase"] == "DONE" and m["tasks"] == ["M1-z"] and asked(team).count("CTO:spec.json") == 1, m


def test_solo_that_does_not_work_out_gets_a_pair(team):
    team["w"].script["spec.json"] = [{**SMALL, "tasks": [step("a")]}]
    team["w"].script["plan.json"] = [{"tasks": [step("a2")]}]
    started(team); blocked(team, "M1-a")
    m = drive(team)
    assert m["phase"] == "DONE" and m["mode"] == "PAIR" and len(plans(team)) == 1


@pytest.mark.parametrize("mode,owner,mib,most", [("", 6, 32000, 6), ("PAIR", 6, 32000, 2), ("MISSION_CRITICAL", 6, 32000, 3),
                                                 ("SOLO", 6, 32000, 1), ("", 4, 32000, 4), ("", 6, 2048 + 600 * 4, 3)])
def test_six_independent_tasks_use_what_mode_owner_and_memory_allow(team, mode, owner, mib, most):
    resubmit(team, mode)
    team["ctl"].max_workers, team["ctl"].memory = owner, lambda: (mib, 0.0)
    tasks = [{**step(x), "scope": [f"{x}.txt", f"test_{x}.py"]} for x in "abcdef"]
    for x in tasks:
        x["contract"]["tdd"] = {"required": True, "tests": ["test_*.py"]}
    team["w"].script["plan.json"] = [{"tasks": tasks}]
    started(team)
    m = mission.load(team["p"].state)
    assert sum(n.startswith("w-") for n in team["w"].open_panes) == most and m["mode"] == (mode or "ELASTIC")


def test_the_ceiling_of_a_finished_mission_does_not_outlive_it(team):
    team["w"].script["spec.json"] = [{**SMALL, "tasks": [step("a")]}]
    started(team)
    assert team["ctl"].ceiling() == 1
    drive(team)
    assert team["ctl"].ceiling() == 3
