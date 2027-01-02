"""Operator commands of S06 and the confinement of Claude's configuration. Real git, CLI and bubblewrap."""
import json, os, subprocess, sys
from pathlib import Path
import pytest
from dte import guard
from dte.project import Project
from dte.store import Store
from test_core import git, make_repo

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("DTE_UNIT", raising=False)
    path = make_repo(tmp_path / "repo")
    Project.init(path)
    return path


def dte(repo, *a, env={}):
    r = subprocess.run([sys.executable, "-m", "dte", *a], cwd=repo, capture_output=True, text=True,
                       env={**os.environ, "PYTHONPATH": str(ROOT), **env})
    return r.returncode, r.stdout + r.stderr


def test_provider_list_enable_disable_and_reset(repo, tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    for name in ("claude", "kilo"):                              # installed here, whatever this machine has
        (tmp_path / "bin" / name).write_text("#!/bin/sh\necho 1.0\n"); (tmp_path / "bin" / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    code, out = dte(repo, "provider", "list")
    assert code == 0 and "claude" in out and "kilo" in out and "kilo: Kilo Code works with prepaid credits" in out
    assert dte(repo, "provider", "enable", "kilo", "--fallback-rank", "1", "--max-workers", "1", "--model", "a/b")[0] == 0
    state = Project.open(repo).state
    assert json.loads((state / "providers.json").read_text())["kilo"] == \
        {"authorized": True, "fallback_rank": 1, "max_workers": 1, "model": "a/b"}
    assert dte(repo, "provider", "disable", "kilo")[0] == 0
    Store(state).meta(down={"claude": {"class": "QUOTA_EXHAUSTED", "until": None}})
    assert "QUOTA_EXHAUSTED" in dte(repo, "provider", "list")[1]
    assert dte(repo, "provider", "reset", "claude")[0] == 0 and Store(state).load()["down"] == {}
    assert dte(repo, "provider", "enable", "nope")[0] == 1


def test_a_worker_cannot_authorize_providers_or_resume_tasks(repo):
    for args in (("provider", "enable", "codex"), ("task", "resume", "T1")):
        code, out = dte(repo, *args, env={"DTE_UNIT": "w-T1"})
        assert code == 1 and "operator" in out


def test_task_needs_and_interrupt_resume(repo):
    assert dte(repo, "task", "add", "T1", "--text", "x", "--scope", "a*", "--accept", "true", "--needs", "resume")[0] == 0
    state = Project.open(repo).state
    assert Store(state).load()["tasks"]["T1"]["needs"] == ["resume"]
    assert dte(repo, "task", "interrupt", "T1")[0] == 1                       # not running
    Store(state).update("T1", task="RUNNING")
    assert dte(repo, "task", "interrupt", "T1")[0] == 0 and Store(state).load()["tasks"]["T1"]["held"] is True
    assert dte(repo, "task", "resume", "T1")[0] == 0
    t = Store(state).load()["tasks"]["T1"]
    assert t["held"] is False and t["parked"] is True
    assert dte(repo, "task", "add", "T2", "--text", "y", "--scope", "b*", "--accept", "true", "--needs", "magic")[0] == 1


@pytest.mark.skipif(not guard.available(), reason="bubblewrap unavailable")
def test_confined_processes_cannot_write_claude_configuration_or_executable(repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    protected = [".claude/settings.json", ".claude/CLAUDE.md", ".claude/hooks/h.sh", ".claude/skills/s/SKILL.md",
                 ".local/bin/claude"]
    open_ = [".claude/projects/p/t.jsonl", ".claude/.credentials.json"]       # the CLI needs to write these
    for name in protected + open_:
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text("original\n")
    monkeypatch.setenv("HOME", str(home))
    project = Project.open(repo)
    script = "; ".join(f'(echo x >> "{home / n}") 2>/dev/null && echo "W {n}"' for n in protected + open_) + "; true"
    r = subprocess.run(guard.Guard(project)(["sh", "-c", script], []), capture_output=True, text=True)
    assert [l[2:] for l in r.stdout.splitlines() if l.startswith("W ")] == open_


@pytest.mark.skipif(not guard.available(), reason="bubblewrap unavailable")
def test_confined_processes_cannot_reach_the_herdr_socket_wherever_its_config_lives(repo, tmp_path, monkeypatch):
    config = tmp_path / "xdg-config"
    (config / "herdr").mkdir(parents=True)
    (config / "herdr/herdr.sock").write_text("control channel")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    r = subprocess.run(guard.Guard(Project.open(repo))(["ls", str(config / "herdr")], []), capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout == ""


def test_a_person_can_review_a_delivery_blocked_by_an_unavailable_reviewer(repo):
    dte(repo, "task", "add", "T1", "--text", "x", "--scope", "a*", "--accept", "true")
    store = Store(Project.open(repo).state)
    store.update("T1", task="RUNNING")
    for step in (dict(delivery="SUBMITTED"), dict(delivery="VERIFIED", review="PENDING", candidate="c" * 40),
                 dict(review="BLOCKED", review_blocked="provider")):
        store.update("T1", **step)
    assert dte(repo, "review", "T1", "--decision", "REJECTED", "--note", "read it")[0] == 0
