"""S11: what a power cut, a NO_GO and a malformed plan leave behind, and how a mission goes on (agents SIMULATED)."""
import pytest

from dte import cli, delivery, mission
from test_core import git, make_repo
from test_s11_mission import drive, step, team  # noqa: F401


def test_refs_lost_in_a_power_cut_are_restored_before_the_final_decision(team):
    """Seen for real: the record said FINAL while the refs written just before were empty files."""
    answers, team["w"].script["decision.json"] = team["w"].script["decision.json"], []
    m = drive(team)
    assert m["phase"] == "FINAL"
    for kind in ("missions", "releases"):
        (team["p"].repo / ".git/refs/dte" / kind / "M1").write_text("")
    team["w"].script["decision.json"] = answers
    team["w"].die("CTO")
    m = drive(team)
    assert m["phase"] == "DONE", m
    assert {git(team["p"].repo, "rev-parse", f"refs/dte/{k}/M1") for k in ("missions", "releases")} == {m["sha"]}


def test_what_the_controller_writes_with_git_survives_a_power_cut(tmp_path, monkeypatch):
    from dte import gitio
    repo = make_repo(tmp_path / "repo")
    assert gitio.git(repo, "config", "--get", "core.fsync") == "committed"
    head = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-qb", "next"); (repo / "n").write_text("n"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "n")
    git(repo, "checkout", "-q", "-B", "work", head)
    seen = []
    monkeypatch.setattr(delivery.os, "sync", lambda: seen.append((repo / "n").exists()))
    delivery.merge(repo, git(repo, "rev-parse", "next"))
    assert seen == [True]


def test_a_ref_that_holds_something_else_is_not_forced(tmp_path):
    from dte import gitio
    repo = make_repo(tmp_path / "repo")
    ref = repo / ".git/refs/dte/x"
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text("garbage\n")
    with pytest.raises(gitio.GitError):
        gitio.keep(repo, "refs/dte/x", git(repo, "rev-parse", "HEAD"))
    assert ref.read_text() == "garbage\n"


NO_GO = {"decision": "NO_GO", "note": "a line of a.txt is too long"}


def test_a_no_go_is_corrected_by_new_tasks_and_judged_again(team):
    team["w"].script["decision.json"].insert(0, NO_GO)
    team["w"].script["plan.json"].append({"tasks": [step("fix", ["a"])]})
    m = drive(team, 80)
    assert m["phase"] == "DONE" and m["tasks"] == ["M1-a", "M1-b", "M1-c", "M1-fix"], m
    assert [n for n, _, _ in team["w"].prompts] == ["CTO", "PE", "CTO", "PE", "CTO"]
    refused = m["refused"][0]
    assert refused["note"] == NO_GO["note"] and refused["sha"] != m["sha"] == git(team["p"].repo, "rev-parse", "HEAD")
    assert NO_GO["note"] in team["w"].prompts[3][2] and "M1-a" in team["w"].prompts[3][2]
    assert NO_GO["note"] in team["w"].prompts[4][2]             # the CTO is told what it had refused
    assert (team["p"].state / "missions/M1/tree/fix.txt").exists()          # and reads the candidate, not the base


def test_corrections_are_bounded_and_the_owner_may_allow_one_more(team):
    team["w"].script["decision.json"][:0] = [NO_GO] * 3
    team["w"].script["plan.json"] += [{"tasks": [step(f"fix{i}")]} for i in range(3)]
    m = drive(team, 150)
    assert m["phase"] == "BLOCKED" and "NO_GO" in m["why"] and len(m["refused"]) == 2 == mission.CORRECTIONS, m
    asked = len(team["w"].prompts)
    mission.retry(team["p"])
    assert drive(team, 80)["phase"] == "DONE"
    assert team["w"].prompts[asked][0] == "PE"                  # never the same question about the same commit


def test_the_pe_may_answer_a_no_go_that_no_task_can_fix(team):
    team["w"].script["decision.json"].insert(0, NO_GO)
    team["w"].script["plan.json"].append({"tasks": [], "reply": "the limit is 100 in tox.ini"})
    m = drive(team, 80)
    assert m["phase"] == "DONE" and len(m["tasks"]) == 3 and "the limit is 100 in tox.ini" in team["w"].prompts[-1][2], m


def test_the_first_plan_cannot_be_empty_even_with_a_reply(team):
    team["w"].script["plan.json"] = [{"tasks": [], "reply": "nothing to do"}] * 2
    assert drive(team)["phase"] == "BLOCKED"


def test_the_cto_knows_what_can_be_checked_here(team):
    drive(team)
    assert "python3 -m pytest" in team["w"].prompts[0][2] and "installed" in team["w"].prompts[0][2]


def test_a_refused_plan_names_every_problem_and_its_task_at_once(team):
    """Seen for real: one vague reason per attempt used up both attempts of a good plan."""
    wrong = {"tasks": [{**step("a"), "tdd": {"required": False}}, {**step("b"), "scope": []}, step("M1-c")]}
    team["w"].script["plan.json"] = [wrong, {"tasks": [{**step("a"), "id": "M1-a"}]}]
    m = drive(team)
    told = team["w"].prompts[2][2]
    assert "task a" in told and "tdd" in told and "`exception`" in told and "task b" in told and "scope" in told
    assert m["phase"] == "DONE" and m["tasks"] == ["M1-a"]          # the mission's own prefix is accepted


@pytest.mark.parametrize("options", [["--unguarded"], ["--isolation", "write"]])
def test_an_unfinished_mission_never_runs_outside_the_strict_sandbox(team, options, monkeypatch, capsys):
    """Its checks were written by a model."""
    from dte import policy
    policy.trust(team["p"].state, team["p"].repo)
    monkeypatch.chdir(team["p"].repo)
    monkeypatch.delenv("DTE_UNIT", raising=False)
    monkeypatch.setattr("sys.argv", ["dte", "start", *options])
    assert cli.main() == 1 and "strict sandbox" in capsys.readouterr().err
