"""From an empty folder to a project ready for its first mission. Real git and CLI; no model, no account."""
import json, os, shutil, subprocess, sys
from pathlib import Path
import pytest
from dte import bootstrap, mission, profiles
from dte.project import Project
from test_core import git, make_repo

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def world(tmp_path, monkeypatch):
    for k, v in {"HOME": tmp_path / "home", "XDG_STATE_HOME": tmp_path / "xdg", "XDG_RUNTIME_DIR": tmp_path / "run", "GIT_CONFIG_GLOBAL": "/dev/null"}.items():
        monkeypatch.setenv(k, str(v))
    monkeypatch.delenv("DTE_UNIT", raising=False)
    (tmp_path / "home").mkdir()
    return tmp_path


def dte(where, *a, stdin=None, env={}):
    r = subprocess.run([sys.executable, "-m", "dte", *a], cwd=where, capture_output=True, text=True, input=stdin, env={**os.environ, "PYTHONPATH": str(ROOT), **env})
    return r.returncode, r.stdout + r.stderr


def look(where):
    code, out = dte(where, "setup", "--json")
    assert code == 0, out
    found = json.loads(out)
    return found, {s["id"]: s for s in found["steps"]}


def test_an_empty_folder_reaches_the_first_mission_by_the_offered_actions(world):
    path = world / "novo projeto"
    path.mkdir()
    found, steps = look(path)
    assert not found["ready"] and found["state"] == "" and steps["repository"]["state"] == "todo" and steps["commit"]["state"] == "wait"
    for key in ("repository", "trust"):                         # exactly what the screen runs
        _, steps = look(path)
        code, out = dte(path, *steps[key]["actions"][0]["args"])
        assert code == 0, out
    found, steps = look(path)
    assert steps["tests"]["state"] == "done" and "the CTO chooses the language" in steps["tests"]["detail"] and steps["team"]["state"] == "todo"
    everybody = {r: {"provider": "claude", "model": "sonnet"} for r in found["roles"]}
    assert dte(path, "team", "use", "-", stdin=json.dumps(everybody))[0] == 0
    found, steps = look(path)
    assert all(steps[k]["state"] == "done" for k in ("repository", "commit", "trust", "tests", "team"))
    assert git(path, "ls-files") == ".gitignore" and [p["repo"] for p in found["projects"]] == [str(path)]
    text = "linha 1\n" + "- item á\n" * 2000
    code, out = dte(path, "run", "--no-start", "-", stdin=text)
    assert code == 0 and "mission" in out
    m, state = mission.load(Project.open(path).state), Project.open(path).state
    assert m["text"].strip() == text.strip() and m["undecided"] and not profiles.load(state)


def test_files_already_there_are_committed_only_on_the_owners_word_and_never_a_secret(world):
    path = world / "app"
    path.mkdir()
    (path / "main.py").write_text("print(1)\n")
    assert dte(path, "new", str(path))[0] == 0
    _, steps = look(path)
    assert steps["commit"]["state"] == "todo" and steps["commit"]["actions"][0]["warn"] and dte(path, "setup", "commit")[0] == 1
    (path / ".env").write_text("X=1")
    code, out = dte(path, "setup", "commit", "--include-files")
    assert code == 1 and ".env" in out and not bootstrap.look(path)["commits"]
    (path / ".gitignore").write_text(".env\n")
    assert dte(path, "setup", "commit", "--include-files")[0] == 0
    assert set(git(path, "ls-files").split()) == {".gitignore", "main.py"}


def test_home_and_nested_folders_are_refused(world):
    with pytest.raises(bootstrap.Refused, match="HOME"):
        bootstrap.create(world / "home")
    repo = make_repo(world / "repo")
    (repo / "sub").mkdir()
    with pytest.raises(bootstrap.Refused, match="inside the repository"):
        bootstrap.create(repo / "sub")


@pytest.mark.parametrize("files,name", [(["package.json"], "node"), (["go.mod"], "go"), (["Cargo.toml"], "rust"), (["pyproject.toml"], "python"), (["README.md"], "")])
def test_the_language_is_told_by_its_files(files, name):
    assert (profiles.detect(files) or "") == name


def test_a_test_command_of_ones_own_must_report_what_it_ran(world):
    repo = make_repo(world / "repo")
    assert dte(repo, "init")[0] == 0
    code, out = dte(repo, "setup", "tests", "make test ;; spec/*.rb")
    assert code == 1 and "JUnit" in out
    assert dte(repo, "setup", "tests", 'make test OUT="$DTE_REPORT" ;; spec/*.rb')[0] == 0
    assert profiles.load(Project.open(repo).state)["tests"] == ["spec/*.rb"]


def test_the_owners_commands_are_refused_to_a_worker(world):
    repo = make_repo(world / "repo")
    dte(repo, "init")
    for args in (("team", "set", "QA", "codex"), ("setup", "trust"), ("new", "x"), ("provider", "login", "agy")):
        code, out = dte(repo, *args, env={"DTE_UNIT": "w-T1"})
        assert code == 1 and "operator" in out, args


def test_team_from_the_command_line(world):
    repo = make_repo(world / "repo")
    dte(repo, "init")
    assert dte(repo, "team", "set", "DEVELOPERS", "agy:m-1", "--fallback", "codex")[0] == 0
    found, _ = look(repo)
    assert found["team"]["DEVELOPERS"]["model"] == "m-1" and "multi-provider" in found["presets"]
    code, out = dte(repo, "team", "set", "CTO", "kimi")
    assert code == 1 and "interactive use only" in out
    assert {p["id"]: p["evidence"] for p in found["providers"]}["codex"] == "simulated"


def test_an_empty_mission_is_refused(world):
    repo = make_repo(world / "repo")
    dte(repo, "setup", "trust")
    assert dte(repo, "run", "-", stdin=" \n")[0] == 1


def test_a_long_answer_is_refused_and_never_cut(tmp_path):
    from types import SimpleNamespace
    from dte import mission
    p = SimpleNamespace(state=tmp_path)
    mission.save(tmp_path, {"id": "M1", "phase": "WAITING_OWNER", "questions": ["which?"], "answers": [], "history": []})
    with pytest.raises(ValueError, match="at most"):
        mission.answer(p, "x" * (mission.MAX_ANSWER + 1))
    mission.answer(p, "y" * 5000)
    assert len(mission.load(tmp_path)["answers"][0]["answer"]) == 5000


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
@pytest.mark.parametrize("files,good", [
    ({"package.json": "{}", "a.js": "1;"}, True), ({"package.json": '{"type": "module"}', "a.js": "export const a = 1;"}, True),
    ({"package.json": "{}", "src/a.js": "let ="}, False), ({"package.json": "{"}, False), ({"package.json": "{}", "node_modules/x/a.js": "let ="}, True),
    ({"package.json": '{"scripts": {"build": "exit 3"}}'}, False)])
def test_a_node_project_is_built_or_at_least_parsed(tmp_path, files, good):
    from dte import profiles
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    ran = subprocess.run(["bash", "-c", profiles.BUILTIN["node"]["checks"][0]["run"]], cwd=tmp_path, capture_output=True)
    assert (ran.returncode == 0) == good and ran.returncode not in (126, 127)
