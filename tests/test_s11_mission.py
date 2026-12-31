"""S11: a mission in the owner's words becomes a specification, a plan, tasks, gates and a final decision.
CTO, PE and workers are SIMULATED; their files are untrusted input to the controller."""
import json, re
from pathlib import Path

import pytest

from dte import cli, mission, policy, sandbox
from test_controller import World, Agent, deliver, task  # noqa: F401
from dte import delivery
from dte.controller import Controller
from dte.project import Project
from dte.store import Store
from test_core import git, make_repo

SPEC = {"objective": "two files", "requirements": ["a", "b"], "acceptance": ["files exist"], "risks": []}


def step(tid, deps=()):
    return {"id": tid, "text": f"create {tid}.txt", "scope": [f"{tid}.txt"], "deps": list(deps), "contract": {
        "objective": tid, "criteria": [{"id": "C1", "text": "exists", "check": {"run": f"test -f {tid}.txt"}}]}}


class Team(World):
    """Panes whose CTO and PE answer by writing the scripted file they were asked for."""
    def __init__(self):
        super().__init__()
        self.script = {"spec.json": [SPEC], "plan.json": [{"tasks": [step("a"), step("b"), step("c", ["a"])]}],
                       "decision.json": [{"decision": "GO", "note": "read the evidence"}]}
        self.prompts = []

    def open(self, name, row, argv, env, cwd):
        super().open(name, row, argv, env, cwd)
        if found := re.search(r"MISSION-OUTPUT: (\S+)", argv[-1]):
            path = Path(found[1])
            self.prompts.append((name, path.name, argv[-1]))
            if answers := self.script[path.name]:
                answer = answers.pop(0)
                if path.name == "decision.json" and isinstance(answer, dict) and "sha" not in answer:
                    answer = {**answer, "sha": re.search(r"CANDIDATE: (\w{40})", argv[-1])[1]}
                if path.name == "decision.json" and isinstance(answer, dict) and answer.get("decision") == "GO":
                    every = [{"item": n, "met": True, "evidence": "read"} for n in range(1, 9)]
                    answer = {"acceptance": every, "requirements": every, "settled": every, "findings": [], **answer}
                path.write_text(json.dumps(answer) if not isinstance(answer, str) else answer)


@pytest.fixture
def team(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    repo = make_repo(tmp_path / "repo")
    (repo / "test_ok.py").write_text("def test_ok():\n    assert True\n")
    (repo / "a.txt").unlink(missing_ok=True)              # what the missions here create must not exist already
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "tests")
    p = Project.init(repo)
    store, world = Store(p.state), Team()
    from dte import profiles
    profiles.save(p.state, profiles.builtin("python"))
    ctl = Controller(p, store, world, Agent(), processes=world, max_workers=3, stall_s=60, clock=lambda: 1000.0,
                     memory=lambda: (32000, 0.0), wrap=lambda argv, rw: argv,
                     planner=lambda items: cli.register(p, items))
    mission.submit(p, store, "please create the two files")
    return dict(p=p, s=store, w=world, ctl=ctl)


def drive(t, ticks=40):
    for _ in range(ticks):
        t["ctl"].tick()
        for tid, task_ in t["s"].load()["tasks"].items():
            if task_["task"] == "RUNNING" and f"w-{tid}" in t["w"].live and not (t["s"].outbox(tid) / "handoff.json").exists() \
                    and task_["delivery"] == "NONE":
                name = tid.split("-")[1]
                deliver(t, tid, f"{name}.txt")
        if mission.load(t["p"].state)["phase"] in ("DONE", "BLOCKED", "WAITING_OWNER"):
            break
    return mission.load(t["p"].state)


def test_a_mission_runs_from_specification_to_a_final_decision_without_the_owner(team):
    m = drive(team)
    assert m["phase"] == "DONE", m
    assert [n for n, _, _ in team["w"].prompts] == ["CTO", "PE", "CTO"]
    assert m["tasks"] == ["M1-a", "M1-b", "M1-c"] and team["s"].load()["tasks"]["M1-c"]["deps"] == ["M1-a"]
    assert {k: g["state"] for k, g in m["gates"].items()} == {"DEVOPS": "PASS", "QA": "PASS", "SECURITY": "PASS"}
    assert git(team["p"].repo, "rev-parse", "refs/dte/releases/M1") == m["sha"] == git(team["p"].repo, "rev-parse", "HEAD")
    assert m["decision"]["decision"] == "GO" and "please create the two files" in team["w"].prompts[0][2]


@pytest.mark.parametrize("plan,why", [
    ({"tasks": [{**step("a"), "gate": ["/etc/passwd"]}]}, "fields"),
    ({"tasks": [{**step("a"), "accept": "true"}]}, "fields"),
    ({"tasks": [{**step("a"), "contract": "/home/x/secret.json"}]}, "contract"),
    ({"tasks": [{**step("a"), "scope": ["../x"]}]}, "scope"),
    ({"tasks": [{**step("a"), "scope": [".git/config"]}]}, "scope"),
    ({"tasks": [{**step("a"), "contract": {"objective": "o", "criteria": [{"id": "C1", "text": "t", "justification": "j"}]}}]}, "verif"),
    ({"tasks": [step("a", ["b"]), step("b", ["a"])]}, "graph"),
    ({"tasks": []}, "tasks"),
    ("not json", "JSON"),
])
def test_a_plan_is_untrusted_and_creates_nothing_when_wrong(team, plan, why):
    team["w"].script["plan.json"] = [plan] * 5
    m = drive(team)
    assert m["phase"] == "BLOCKED" and why in m["why"] and team["s"].load()["tasks"] == {}, m
    form = why in ("fields", "contract", "JSON")                  # asked again for its form more times than for its content, but not for ever
    assert sum(n == "PE" for n, _, _ in team["w"].prompts) == (1 + mission.RECOVERIES if form else mission.ATTEMPTS) and why in team["w"].prompts[-1][2]


def test_a_product_question_waits_for_the_owner_and_the_answer_reaches_the_cto(team):
    team["w"].script["spec.json"] = [{**SPEC, "questions": ["CSV or JSON?"]}, SPEC]
    m = drive(team)
    assert m["phase"] == "WAITING_OWNER" and m["questions"] == ["CSV or JSON?"] and team["s"].load()["tasks"] == {}
    mission.answer(team["p"], "JSON")
    assert drive(team)["phase"] == "DONE" and "JSON" in team["w"].prompts[1][2]


def test_a_blocked_gate_keeps_the_candidate_and_no_final_decision_is_asked(team):
    from dte import release
    release.set_check(team["p"], "QA", "test ! -f a2.txt && test ! -f b.txt")
    m = drive(team)
    assert m["phase"] == "BLOCKED" and "QA=FAIL" in m["why"] and len(m["sha"]) == 40
    assert git(team["p"].repo, "rev-parse", "refs/dte/missions/M1") == m["sha"]
    assert "decision.json" not in [f for _, f, _ in team["w"].prompts]
    release.set_check(team["p"], "QA", "")
    mission.retry(team["p"])
    assert drive(team)["phase"] == "DONE"


def test_a_role_cannot_invent_approval(team):
    team["w"].script["decision.json"] = [{"decision": "GO", "note": "x", "sha": "0" * 40}] * 2
    m = drive(team)
    assert m["phase"] == "BLOCKED" and "sha" in m["why"] and not m.get("decision")


def test_an_agent_that_ends_without_an_answer_is_tried_again_then_blocks(team):
    team["w"].script["spec.json"] = []
    for _ in range(3):
        team["ctl"].tick()
        team["w"].die("CTO")
    team["ctl"].tick()
    assert mission.load(team["p"].state)["phase"] == "BLOCKED"


def test_one_mission_at_a_time(team):
    with pytest.raises(ValueError, match="already"):
        mission.submit(team["p"], team["s"], "another")


def test_a_planning_agent_is_an_agent_with_a_clean_read_only_checkout(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "st"))
    repo = make_repo(tmp_path / "repo"); (repo / ".env").write_text("UNTRACKED-SECRET")
    p = Project.init(repo)
    out = p.state / "missions/M1/out"; out.mkdir(parents=True)
    mission.checkout(p, "M1", git(repo, "rev-parse", "HEAD"))
    tree = p.state / "missions/M1/tree"
    assert (tree / ".git").is_dir() and not (tree / ".env").exists()
    argv = sandbox.Sandbox(p, {**policy.DEFAULTS})(["claude", "x"], [out])
    text = " ".join(argv)
    assert f"--ro-bind {tree} {p.repo}" in text and "agent-home/missions" in text
    assert text.index(f"--ro-bind {tree} {p.repo}") < text.index(f"--ro-bind {p.repo}/.git {p.repo}/.git")


def test_run_prepares_a_branch_and_records_the_mission(tmp_path, monkeypatch):
    from test_s08_profiles import cli as run_cli
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    repo = make_repo(tmp_path / "repo")
    (repo / "pyproject.toml").write_text("[project]\nname='x'\nversion='0'\n"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "p")
    out = run_cli(tmp_path, "run", "do it")
    assert out.returncode == 1 and "dte trust" in out.stderr
    assert run_cli(tmp_path, "run", "do it", DTE_UNIT="CTO").returncode == 1
    assert run_cli(tmp_path, "trust").returncode == 0
    out = run_cli(tmp_path, "run", "do it", "--no-start")
    assert out.returncode == 0, out.stderr
    assert git(repo, "branch", "--show-current") == "mission/M1"
    shown = run_cli(tmp_path, "progress").stdout
    assert "M1" in shown and "SPEC" in shown


def test_a_crash_right_after_the_plan_is_registered_does_not_lose_the_mission(team, monkeypatch):
    real, calls = mission.save, []

    def dies_once(state, m):
        if m["phase"] == "EXECUTING" and not calls:
            calls.append(1); raise KeyboardInterrupt
        real(state, m)
    monkeypatch.setattr(mission, "save", dies_once)
    with pytest.raises(KeyboardInterrupt):
        drive(team)
    assert len(team["s"].load()["tasks"]) == 3
    assert drive(team)["phase"] == "DONE"


def test_mission_work_is_only_integrated_and_judged_on_its_own_branch(team):
    repo = team["p"].repo
    wanted = git(repo, "branch", "--show-current")
    for _ in range(3):
        team["ctl"].tick()
    git(repo, "switch", "-q", "-c", "elsewhere")
    m = drive(team, 8)
    assert m["phase"] == "EXECUTING" and wanted in m["why"], m
    assert not [t for t in team["s"].load()["tasks"].values() if t["delivery"] == "INTEGRATED"]
    git(repo, "switch", "-q", wanted)
    assert drive(team)["phase"] == "DONE"


def test_a_project_whose_tests_already_fail_blocks_before_any_agent_is_asked(tmp_path, team):
    repo = team["p"].repo
    (repo / "test_ok.py").write_text("def test_ok():\n    assert False\n"); git(repo, "commit", "-qam", "broken")
    m = mission.load(team["p"].state); m["base"] = git(repo, "rev-parse", "HEAD"); mission.save(team["p"].state, m)
    team["s"].meta(head=m["base"])
    m = drive(team, 4)
    assert m["phase"] == "BLOCKED" and "before the mission" in m["why"] and team["w"].prompts == []


def test_the_python_profile_sees_tests_in_subpackages():
    from fnmatch import fnmatch
    from dte import profiles
    globs = profiles.builtin("python")["tests"]
    for path in ("tests/a.py", "pkg/tests/test_a.py", "pkg/test_a.py", "test_a.py"):
        assert any(fnmatch(path, g) for g in globs), path
    assert not any(fnmatch("pkg/a.py", g) for g in globs)


def _with_check(command, scope="a.txt"):
    return {"tasks": [{**step("a"), "scope": [scope], "contract": {
        "objective": "o", "criteria": [{"id": "C1", "text": "t", "check": {"run": command}}]}}]}


@pytest.mark.parametrize("command,missing", [
    ("python3 -m no_such_linter_xyz a.txt", "no_such_linter_xyz"),
    ("test -f a.txt && no-such-binary-xyz a.txt", "no-such-binary-xyz"),
    ("X=1 python -m coverage_xyz run -m pytest", "coverage_xyz"),
])
def test_a_check_needing_a_tool_the_sandbox_lacks_is_refused_at_planning(team, command, missing):
    team["w"].script["plan.json"] = [_with_check(command), _with_check(command)]
    m = drive(team)
    assert m["phase"] == "BLOCKED" and missing in m["why"] and team["s"].load()["tasks"] == {}, m


@pytest.mark.parametrize("command,scope", [
    ("echo done | grep -q done; python3 -m pytest -q test_ok.py && test -f a.txt", "a.txt"),
    ("if [ -f a.txt ]; then true; else false; fi", "a.txt"),
    ("python3 -m newmod > /dev/null", "newmod.py"),
    ("python3 -c \"import sys; sys.exit(0)\" && ./tool_to_be_written.sh", "a.txt"),
])
def test_a_check_on_available_or_still_unwritten_things_is_accepted(team, command, scope):
    team["w"].script["plan.json"] = [_with_check(command, scope)]
    team["ctl"].tick()
    for _ in range(6):
        team["ctl"].tick()
    assert team["s"].load()["tasks"], mission.load(team["p"].state)


NO_TDD = '"tdd": {"required": false, "exception": why}'


def documented(exception):
    guide = step("guide")
    guide["contract"]["tdd"] = {"required": False, "tests": [], **exception}         # as the PE wrote it in BENCH-01
    return {"tasks": [step("a"), guide]}


def test_the_first_planning_request_says_how_a_task_without_tdd_is_written(team):
    drive(team)
    first = next(text for _, name, text in team["w"].prompts if name == "plan.json")
    assert "THIS IS A CORRECTION" not in first and first.count(NO_TDD) == 1


def test_a_documentation_task_written_as_requested_does_not_block_the_plan(team):
    team["w"].script["plan.json"] = [documented({"exception": "documentation only"})]
    m = drive(team)
    assert m["phase"] == "DONE" and [n for _, n, _ in team["w"].prompts].count("plan.json") == 1


def test_a_task_without_tdd_still_has_to_say_why(team):
    team["w"].script["plan.json"] = [documented({})] * 3
    m = drive(team)
    assert m["phase"] == "BLOCKED" and "task guide: tasks[1]: contract: tdd that is not required needs an `exception`" in m["why"]
