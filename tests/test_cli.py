"""REAL CLI and git; no terminal backend involved."""
import json, os, subprocess, sys
from pathlib import Path
from test_core import git, make_repo

ROOT = Path(__file__).resolve().parents[1]


def dte(*a, cwd, tmp, ok=True):
    r = subprocess.run([sys.executable, "-m", "dte", *a], cwd=cwd, capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=str(ROOT), XDG_STATE_HOME=str(tmp / "xdg")))
    assert (r.returncode == 0) == ok, r.stdout + r.stderr
    return r.stdout + r.stderr


def test_refuses_directories_that_are_not_an_initialised_project(tmp_path):
    repo = make_repo(tmp_path / "r")
    for cmd in ("status", "start", "stop", "attach"):
        assert "dte init" in dte(cmd, cwd=repo, tmp=tmp_path, ok=False)
    assert "not a git repository" in dte("status", cwd=tmp_path, tmp=tmp_path, ok=False)


def test_init_add_status_and_handoff(tmp_path):
    repo = make_repo(tmp_path / "r"); gate = tmp_path / "gate.sh"; gate.write_text("true\n")
    dte("init", cwd=repo, tmp=tmp_path)
    dte("task", "add", "T1", "--text", "make it", "--scope", "a*", "--accept", "true", "--gate", str(gate),
        cwd=repo, tmp=tmp_path)
    out = dte("status", cwd=repo, tmp=tmp_path)
    assert "controller: stopped" in out and "T1" in out and "PENDING" in out and "NONE" in out and "ABSENT" in out
    assert "already exists" in dte("task", "add", "T1", "--text", "x", "--scope", "a", "--accept", "true",
                                   cwd=repo, tmp=tmp_path, ok=False)
    assert "invalid" in dte("task", "add", "../x", "--text", "x", "--scope", "a", "--accept", "true",
                            cwd=repo, tmp=tmp_path, ok=False)
    box = tmp_path / "box"; box.mkdir()
    dte("handoff", str(box), "did it", cwd=repo, tmp=tmp_path)
    assert json.loads((box / "handoff.json").read_text())["commit"] == git(repo, "rev-parse", "HEAD")
    assert "too many" in dte("start", "--max-workers", "7", cwd=repo, tmp=tmp_path, ok=False)


def test_stop_refuses_to_run_inside_its_own_pane_and_a_failed_add_can_be_retried(tmp_path, monkeypatch):
    repo = make_repo(tmp_path / "r"); monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    dte("init", cwd=repo, tmp=tmp_path)
    pid = json.loads((next((tmp_path / "xdg/dte").iterdir()) / "project.json").read_text())
    from dte.project import Project
    monkeypatch.setenv("DTE_OWNER", Project.open(repo).id)
    assert "inside a pane" in dte("stop", cwd=repo, tmp=tmp_path, ok=False)
    monkeypatch.delenv("DTE_OWNER")
    add = ("task", "add", "T2", "--text", "x", "--scope", "a", "--accept", "true")
    assert "unknown dependencies" in dte(*add, "--dep", "T1", cwd=repo, tmp=tmp_path, ok=False)
    dte(*add, cwd=repo, tmp=tmp_path)


def test_context_records_mission_bundle_checkpoint_notes_and_skills(tmp_path):
    repo = make_repo(tmp_path / "r")
    dte("init", cwd=repo, tmp=tmp_path)
    dte("mission", "--mission", "ship slugs", "--sprint", "S1", "--next", "audit", cwd=repo, tmp=tmp_path)
    dte("context", "add", "d1", "--category", "architecture", "--title", "files only", "--body", "No database.",
        "--topic", "storage", "--path", "a*", cwd=repo, tmp=tmp_path)
    assert "already decided" in dte("context", "add", "d2", "--category", "architecture", "--title", "db",
                                    "--body", "x", "--topic", "storage", cwd=repo, tmp=tmp_path, ok=False)
    assert "No database." in dte("context", "show", "d1", cwd=repo, tmp=tmp_path)
    assert "d1" in dte("context", "list", cwd=repo, tmp=tmp_path)
    dte("task", "add", "T1", "--text", "make it", "--scope", "a*", "--accept", "true", "--min-tests", "2",
        cwd=repo, tmp=tmp_path)
    out = dte("context", "bundle", "T1", cwd=repo, tmp=tmp_path)
    assert "# Identity: WORKER" in out and "ship slugs" in out and "No database." in out and "2 test" in out
    assert "no checkpoint" in dte("checkpoint", "T1", cwd=repo, tmp=tmp_path)
    box = tmp_path / "box"; box.mkdir()
    dte("note", str(box), "tried x", cwd=repo, tmp=tmp_path)
    assert json.loads((box / "notes.jsonl").read_text()) == "tried x"
    assert "superpowers:test-driven-development" in dte("skills", "WORKER", cwd=repo, tmp=tmp_path)
    assert "not running" in dte("task", "replace", "T1", cwd=repo, tmp=tmp_path, ok=False)
