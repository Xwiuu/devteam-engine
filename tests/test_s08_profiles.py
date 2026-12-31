"""CLI surface and project profiles. REAL tools (pytest, cargo), REAL bubblewrap, no model."""
import json, os, shutil, subprocess, sys
from pathlib import Path
import pytest
from dte import delivery, guard, profiles, quality, review
from dte.project import Project
from dte.store import Store
from test_core import git, make_repo

ROOT = Path(__file__).resolve().parents[1]


def cli(tmp_path, *args, **extra):
    environment = {k: v for k, v in os.environ.items() if k != "DTE_UNIT"}
    environment.update(PYTHONPATH=str(ROOT), XDG_STATE_HOME=str(tmp_path / "xdg"), **extra)
    return subprocess.run([sys.executable, "-m", "dte", *args], cwd=tmp_path / "repo", env=environment,
                          capture_output=True, text=True, timeout=60)


def project(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    make_repo(tmp_path / "repo")
    assert cli(tmp_path, "init").returncode == 0
    return Project.open(tmp_path / "repo")


def test_a_task_takes_a_contract_and_freezes_it_with_the_profile(tmp_path, monkeypatch):
    p = project(tmp_path, monkeypatch)
    contract = tmp_path / "c.json"
    contract.write_text(json.dumps({"objective": "o", "criteria": [{"id": "C1", "text": "t", "tests": ["test_a"]}]}))
    assert cli(tmp_path, "profile", "set", "python").returncode == 0
    out = cli(tmp_path, "task", "add", "T1", "--text", "x", "--scope", "a.py", "--contract", str(contract))
    assert out.returncode == 0, out.stderr
    criteria = p.state / "criteria/T1"
    frozen = json.loads((criteria / "contract.json").read_text())
    assert [c["id"] for c in frozen["criteria"]] == ["C1", "P-syntax"] and frozen["tdd"]["required"] is False
    assert "pytest" in json.loads((criteria / "criteria.json").read_text())["command"]
    assert Store(p.state).load()["tasks"]["T1"]["digest"] == delivery._digest(criteria)


def test_an_invalid_contract_records_nothing(tmp_path, monkeypatch):
    p = project(tmp_path, monkeypatch)
    bad = tmp_path / "c.json"
    bad.write_text(json.dumps({"objective": "o", "criteria": [{"id": "C1", "text": "t"}]}))
    out = cli(tmp_path, "task", "add", "T1", "--text", "x", "--scope", "a", "--accept", "true", "--contract", str(bad))
    assert out.returncode == 1 and "exactly one of" in out.stderr and not (p.state / "criteria/T1").exists()


def test_profiles_are_an_operator_setting(tmp_path, monkeypatch):
    project(tmp_path, monkeypatch)
    assert cli(tmp_path, "profile", "set", "python", DTE_UNIT="w-T1").returncode == 1
    assert cli(tmp_path, "profile", "set", "cobol").returncode == 1          # nothing that was not qualified
    custom = tmp_path / "p.json"
    custom.write_text(json.dumps({"name": "mine", "test": "make test", "checks": [{"id": "lint", "run": "make lint"}]}))
    assert cli(tmp_path, "profile", "set", str(custom)).returncode == 0
    assert "mine" in cli(tmp_path, "profile").stdout and "make lint" in cli(tmp_path, "profile").stdout
    assert cli(tmp_path, "profile", "clear").returncode == 0 and "no profile" in cli(tmp_path, "profile").stdout


def test_a_worker_cannot_record_a_verdict_and_findings_are_structured(tmp_path):
    make_repo(tmp_path / "repo")
    args = ["verdict", str(tmp_path), "--sha", "a" * 40, "--decision", "CHANGES_REQUESTED", "--note", "n",
            "--defect", "C1|major|clamp(5,5) returns 4|C1 check"]
    assert cli(tmp_path, *args, DTE_UNIT="w-T1").returncode == 1 and not (tmp_path / "verdict.json").exists()
    assert cli(tmp_path, *args).returncode == 0
    v = review.parse((tmp_path / "verdict.json").read_bytes())
    assert v["defects"][0]["criterion"] == "C1" and v["defects"][0]["severity"] == "major"
    assert cli(tmp_path, *args[:-1], "only two|fields").returncode == 1


def test_quality_command_shows_gates_staleness_and_tampered_evidence(tmp_path, monkeypatch):
    p = project(tmp_path, monkeypatch)
    cli(tmp_path, "task", "add", "T1", "--text", "x", "--scope", "a", "--accept", "true")
    assert "no quality result" in cli(tmp_path, "quality", "T1").stdout
    from dte.records import Records
    ref = Records(p.state).evidence("T1", "quality", {"a": 1})
    Store(p.state).update("T1", quality={"sha": "a" * 40, "gates": quality.empty("a" * 40)}, candidate="b" * 40,
                          evidence_refs=[ref])
    out = cli(tmp_path, "quality", "T1").stdout
    assert "STALE" in out and "NOT_RUN" in out and "evidence intact" in out
    tip = git(p.repo, "rev-parse", "HEAD")
    git(p.repo, "branch", "dte/T1", tip)
    Store(p.state).update("T1", quality={"sha": "b" * 40, "gates": quality.empty("b" * 40)})
    assert "STALE" in cli(tmp_path, "quality", "T1").stdout          # the branch moved after that result
    path = p.state / ref
    path.write_text(path.read_text().replace('"a": 1', '"a": 2'))
    assert "TAMPERED" in cli(tmp_path, "quality", "T1").stdout


def candidate(tmp_path, monkeypatch, name, base, change):
    """A repository with `base`, a task branch with `change`, verified under the profile inside bubblewrap."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    repo = make_repo(tmp_path / "repo")
    def write(root, files):
        for f, text in files.items():
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text(text)
        git(root, "add", "-A"); git(root, "commit", "-qm", "c")
    write(repo, base)
    p = Project.init(repo)
    tree = p.state / "worktrees/T1"
    git(repo, "worktree", "add", "-q", "-b", "task", str(tree))
    write(tree, change)
    criteria = p.state / "criteria/T1"
    command, files, contract = profiles.apply(profiles.builtin(name), None, "objective", None)
    digest = delivery.freeze_criteria(criteria, command, files, contract=contract)
    return delivery.verify(repo, tree, "task", git(tree, "rev-parse", "HEAD"), ["*"], criteria, digest,
                           p.state / "verify/v", git(repo, "rev-parse", "HEAD"), wrap=guard.Guard(p))


needs_bwrap = pytest.mark.skipif(not guard.available(), reason="bubblewrap cannot confine here")


@needs_bwrap
@pytest.mark.parametrize("body,ok", [("return a + b", True), ("return a - b", False), ("return (", False)])
def test_python_profile_with_real_pytest(tmp_path, monkeypatch, body, ok):
    base = {"conftest.py": "", "tests/test_old.py": "def test_old():\n    assert True\n"}
    change = {"add.py": f"def add(a, b):\n    {body}\n",
              "tests/test_add.py": "from add import add\ndef test_add():\n    assert add(2, 3) == 5\n"}
    if ok:
        _, evidence = candidate(tmp_path, monkeypatch, "python", base, change)
        assert evidence["tests"] == 2 and evidence["gates"]["QA"]["state"] == "PASS"
    else:
        with pytest.raises(delivery.Refused):
            candidate(tmp_path, monkeypatch, "python", base, change)


@needs_bwrap
@pytest.mark.skipif(not shutil.which("cargo"), reason="no cargo")
@pytest.mark.parametrize("op,ok", [("+", True), ("-", False)])
def test_rust_profile_with_real_cargo(tmp_path, monkeypatch, op, ok):
    base = {"Cargo.toml": '[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n',
            "src/lib.rs": "", ".gitignore": "target\nCargo.lock\n"}
    change = {"src/lib.rs": f"pub fn add(a: i32, b: i32) -> i32 {{ a {op} b }}\n",
              "tests/add.rs": "#[test]\nfn adds() { assert_eq!(demo::add(2, 3), 5); }\n"}
    if ok:
        _, evidence = candidate(tmp_path, monkeypatch, "rust", base, change)
        assert evidence["tests"] == 1 and [c["state"] for c in evidence["criteria"]] == ["PASS"]
    else:
        with pytest.raises(delivery.Refused, match="adds"):
            candidate(tmp_path, monkeypatch, "rust", base, change)
