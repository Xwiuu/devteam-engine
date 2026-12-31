"""Sprint gates (pure) and the S05 commands (real CLI)."""
import json
import pytest
from dte import sprint
from test_cli import dte
from test_core import git, make_repo

DONE = {"T1": {"task": "DONE", "delivery": "INTEGRATED", "review": "ACCEPTED"}}
SHA = "a" * 40


def status(data, head=SHA):
    return {s: v for s, v in sprint.progress(data, head)}


def test_stages_follow_the_tasks_and_unqualified_gates_are_never_approved_by_the_system():
    assert status({"tasks": {}})["PLAN"] == "OPEN"
    busy = {"tasks": {"T1": {"task": "RUNNING", "delivery": "VERIFIED", "review": "PENDING"}}}
    s = status(busy)
    assert (s["PLAN"], s["WORK"], s["REVIEW"], s["INTEGRATION"]) == ("DONE", "DONE", "OPEN", "WAITING")
    s = status({"tasks": DONE})
    assert s["INTEGRATION"] == "DONE" and s["DEVOPS"] == "NOT_QUALIFIED" and s["QA"] == s["CTO_FINAL"] == "WAITING"


def test_gates_are_decided_in_order_on_the_integrated_revision_and_go_stale():
    data = {"tasks": DONE}
    with pytest.raises(ValueError, match="integrat"):
        sprint.decide({"tasks": {}}, "DEVOPS", "APPROVED", SHA, "x")
    with pytest.raises(ValueError, match="DEVOPS"):
        sprint.decide(data, "QA", "APPROVED", SHA, "x")
    with pytest.raises(ValueError, match="evidence"):
        sprint.decide(data, "DEVOPS", "APPROVED", SHA, " ")
    data["gates"] = sprint.decide(data, "DEVOPS", "APPROVED", SHA, "built by hand")
    s = status(data)
    assert s["DEVOPS"] == "APPROVED (manual)" and s["QA"] == "NOT_QUALIFIED"
    assert status(data, head="b" * 40)["DEVOPS"] == "STALE"
    data["gates"] = sprint.decide(data, "QA", "REFUSED", SHA, "bug")
    assert status(data)["QA"] == "REFUSED (manual)" and status(data)["SECURITY"] == "WAITING"


SIX = [{"id": i, "text": f"do {i}", "scope": [f"{i}*"], "accept": "true", "deps": d} for i, d in
       [("T6", ["T4", "T5"]), ("T4", ["T1", "T2"]), ("T5", ["T3"]), ("T1", []), ("T2", []), ("T3", [])]]


def test_plan_validates_the_whole_graph_before_registering_anything(tmp_path):
    repo = make_repo(tmp_path / "r"); dte("init", cwd=repo, tmp=tmp_path)
    plan = tmp_path / "plan.json"
    cycle = [dict(SIX[0], id="A", deps=["B"]), dict(SIX[1], id="B", deps=["A"])]
    for bad, why in ((cycle, "cycle"), ([dict(SIX[3], deps=["NOPE"])], "NOPE"), ([SIX[3], SIX[3]], "twice")):
        plan.write_text(json.dumps(bad))
        assert why in dte("plan", str(plan), cwd=repo, tmp=tmp_path, ok=False)
    assert "do " not in dte("status", cwd=repo, tmp=tmp_path) and "T1" not in dte("status", cwd=repo, tmp=tmp_path)
    plan.write_text(json.dumps(SIX))
    dte("mission", "--mission", "m1", "--sprint", "S5", cwd=repo, tmp=tmp_path)
    dte("plan", str(plan), cwd=repo, tmp=tmp_path)
    shown = json.loads(dte("task", "show", "T4", cwd=repo, tmp=tmp_path))
    for key in ("task_id", "mission_id", "sprint_id", "specification", "acceptance", "dependencies", "scope",
                "priority", "state", "worker", "branch", "worktree", "base", "candidate", "evidence", "checkpoint",
                "blocking_reason"):
        assert key in shown
    assert shown["mission_id"] == "m1" and shown["sprint_id"] == "S5" and shown["dependencies"] == ["T1", "T2"]


def test_review_gate_and_sprint_commands(tmp_path):
    repo = make_repo(tmp_path / "r"); dte("init", cwd=repo, tmp=tmp_path)
    dte("task", "add", "T1", "--text", "x", "--scope", "a*", "--accept", "true", "--priority", "3",
        cwd=repo, tmp=tmp_path)
    assert "not under review" in dte("review", "T1", "--decision", "ACCEPTED", "--note", "n", cwd=repo,
                                     tmp=tmp_path, ok=False)
    box = tmp_path / "v"; box.mkdir()
    dte("verdict", str(box), "--sha", SHA, "--decision", "BLOCKED", "--note", "why", cwd=repo, tmp=tmp_path)
    assert json.loads((box / "verdict.json").read_text()) == {"sha": SHA, "decision": "BLOCKED", "note": "why"}
    assert "integrat" in dte("gate", "DEVOPS", "--verdict", "APPROVED", "--evidence", "e", cwd=repo, tmp=tmp_path,
                             ok=False)
    out = dte("sprint", cwd=repo, tmp=tmp_path)
    assert "PLAN" in out and "CTO_FINAL" in out and "APPROVED" not in out
    assert "no handoffs" in dte("handoffs", cwd=repo, tmp=tmp_path)


def test_operator_decisions_are_refused_from_inside_a_worker(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "r"); dte("init", cwd=repo, tmp=tmp_path)
    monkeypatch.setenv("DTE_UNIT", "w-T1")
    for cmd in (("review", "T1", "--decision", "ACCEPTED", "--note", "n"),
                ("gate", "QA", "--verdict", "APPROVED", "--evidence", "e")):
        assert "operator" in dte(*cmd, cwd=repo, tmp=tmp_path, ok=False)
