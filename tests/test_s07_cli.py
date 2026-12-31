"""Operator commands: budgets and diagnostics, on a real project with no controller running."""
import json, os, subprocess, sys
from pathlib import Path
from dte import budget, diagnose
from dte.project import Project
from dte.store import Store
from test_core import make_repo
from test_controller import add, deliver, env, task  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[1]


def cli(tmp_path, *args, **extra):
    environment = {**os.environ, "PYTHONPATH": str(ROOT), "XDG_STATE_HOME": str(tmp_path / "xdg"), **extra}
    environment.pop("DTE_UNIT", None) if "DTE_UNIT" not in extra else None
    return subprocess.run([sys.executable, "-m", "dte", *args], cwd=tmp_path / "repo", env=environment,
                          capture_output=True, text=True, timeout=60)


def test_budgets_are_set_listed_and_refused_to_workers(tmp_path):
    make_repo(tmp_path / "repo"); cli(tmp_path, "init")
    assert cli(tmp_path, "budget", "set", "task_output_tokens", "5000").returncode == 0
    assert "task_output_tokens = 5000" in cli(tmp_path, "budget").stdout
    assert cli(tmp_path, "budget", "set", "task_output_tokens", "-1").returncode == 1
    assert cli(tmp_path, "budget", "set", "nonsense", "1").returncode != 0
    assert cli(tmp_path, "budget", "set", "task_minutes", "1", DTE_UNIT="w-T1").returncode == 1
    assert cli(tmp_path, "budget", "unset", "task_output_tokens").returncode == 0
    assert "no budgets" in cli(tmp_path, "budget").stdout


def test_diagnose_reports_resources_tokens_budgets_and_providers(tmp_path):
    make_repo(tmp_path / "repo"); cli(tmp_path, "init")
    out = cli(tmp_path, "diagnose")
    assert out.returncode == 0, out.stderr
    for section in ("host:", "processes:", "workers:", "blocks:", "tokens", "budgets", "providers:"):
        assert section in out.stdout
    assert "available" in out.stdout and "swap" in out.stdout


def test_each_block_comes_with_what_a_person_can_do():
    data = {"admission": "memory low: 100 MiB available, need 3248", "tasks": {
        "T1": {"task": "RUNNING", "attention": "reviewer is waiting for a person"},
        "T2": {"task": "RUNNING", "attention": "stalled: no progress"},
        "T3": {"task": "RUNNING", "attention": "task budget exhausted (9/5 output tokens): `dte task resume`"},
        "T4": {"task": "DONE", "attention": ""}}}
    lines = "\n".join(diagnose.blocks(data))
    assert "memory low" in lines and "close other programs" in lines
    assert "dte review T1" in lines and "trust" in lines and "dte budget" in lines and "T4" not in lines


def test_review_and_integration_time_are_recorded(env):
    add(env, "T1"); env["ctl"].tick(); deliver(env, "T1")
    env["now"][0] += 5; env["ctl"].tick()
    t = task(env, "T1")
    assert t["task"] == "DONE" and t["done_at"] >= t["first_started"] and t["review_s"] >= 0 and t["integration_s"] >= 0
