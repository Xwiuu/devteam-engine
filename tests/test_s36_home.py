"""A HOME that is itself a Git repository is never the project, whatever door is used; a folder inside it can be one of its own."""
import json, os, re, subprocess, sys, time
from pathlib import Path
import pytest
from dte import bootstrap, policy, project, setup, team
from dte.project import Project, ProjectError
from test_s23_tui import screen  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[1]
ME = {f"GIT_{who}_{what}": "t@example.invalid" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}


def git(path, *args):
    return subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, check=True, env={**os.environ, **ME}).stdout.strip()


@pytest.fixture
def home(tmp_path, monkeypatch):
    """HOME is a repository with a history, like that of somebody who keeps their dotfiles in Git."""
    home = tmp_path / "people/home"
    (home / "code/new").mkdir(parents=True)
    git(home, "init", "-q", "-b", "main"); git(home, "config", "maintenance.auto", "false"); git(home, "config", "gc.auto", "0"); (home / "private.txt").write_text("mine"); git(home, "add", "private.txt"); git(home, "commit", "-qm", "home")
    monkeypatch.setenv("HOME", str(home)); monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    for k, v in ME.items():
        monkeypatch.setenv(k, v)
    return home


def dte(where, *args, **env):
    r = subprocess.run([sys.executable, "-P", "-m", "dte", *args], cwd=where, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       env={**os.environ, "PYTHONPATH": str(ROOT), **env})
    return r.returncode, r.stdout + r.stderr


def print_of(home):
    """Everything of HOME's own repository that could change."""
    return {str(f.relative_to(home)): (f.stat().st_mtime_ns, f.read_bytes()) for f in (home / ".git").rglob("*") if f.is_file()}


@pytest.mark.parametrize("args", [("init",), ("trust",), ("setup", "trust"), ("setup", "commit"), ("setup", "tests", "x"), ("run", "do it"), ("research", "ask it"), ("start",), ("_serve",),
                                  ("team", "set", "CTO", "claude"), ("policy", "set", "api_max_usd", "1"), ("profile", "set", "python")])
def test_no_command_adopts_the_repository_of_home(home, tmp_path, args):
    before = print_of(home)
    for where in (home, home / "code", home / "code/new"):
        code, out = dte(where, *args)
        assert code == 1 and ("HOME" in out or "is not a git repository" in out), out
    assert not list((tmp_path / "state").rglob("project.json")) and print_of(home) == before


def test_a_repository_above_home_or_by_another_name_is_refused_too(home, tmp_path, monkeypatch):
    (tmp_path / "people/home/.git").rename(tmp_path / "people/.git")                  # now the folder of all the homes
    with pytest.raises(ProjectError, match="contains your HOME"):
        Project.locate(home / "code")
    (tmp_path / "alias").symlink_to(home)
    assert project.holds_home(tmp_path / "alias") and project.holds_home("/") and not project.holds_home(home / "code")
    monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))                            # the account's own HOME counts, whatever $HOME says
    import pwd
    assert project.holds_home(pwd.getpwuid(os.getuid()).pw_dir)


def test_a_project_an_earlier_version_registered_there_cannot_start_and_can_be_stopped(home, tmp_path):
    p = Project.locate(home, ending=True)
    p.state.mkdir(parents=True)
    (p.state / "project.json").write_text(json.dumps({"repo": str(home), "roots": p.roots()}))
    (p.state / "policy.json").write_text(json.dumps({"trusted": {"repo": str(home), "at": 1}}))
    for args in (("start",), ("_serve",), ("run", "do it"), ("status",)):
        code, out = dte(home, *args)
        assert code == 1 and "never a DTE project" in out
    assert {s["id"]: s for s in setup.steps(home)[1]}["repository"]["actions"][0]["warn"]      # never with one key
    assert dte(home, "stop")[0] == 0
    assert dte(home, "trust", "--revoke")[0] == 0 and not policy.load(p.state)["trusted"]
    with pytest.raises(ValueError, match="HOME"):
        policy.trust(p.state, home)


def test_an_empty_folder_in_home_becomes_a_project_of_its_own(home, tmp_path):
    new, before = home / "code/new", print_of(home)
    steps = {s["id"]: s for s in setup.steps(new)[1]}
    assert steps["repository"]["state"] == "todo" and str(home) in steps["repository"]["detail"] and steps["trust"]["state"] == "wait"
    [offer] = steps["repository"]["actions"]
    assert offer["args"] == ["new", str(new)] and "not touched" in offer["warn"]
    assert dte(new, *offer["args"])[0] == 0
    steps = {s["id"]: s for s in setup.steps(new)[1]}
    assert steps["repository"]["detail"] == str(new) and str(new) in steps["trust"]["detail"] and str(new) in steps["trust"]["actions"][0]["warn"]
    assert dte(new, "setup", "trust") == (0, f"trusted: {new}\n")
    assert Project.open(new).repo == new and print_of(home) == before
    at_home = {s["id"]: s for s in setup.steps(home)[1]}["repository"]
    assert at_home["state"] == "todo" and at_home["actions"] == [] and "never a project" in at_home["detail"]


def test_a_folder_inside_a_real_project_still_belongs_to_it(home):
    app = home / "code/app"
    (app / "src/deep").mkdir(parents=True); git(app, "init", "-q"); git(app, "commit", "-q", "--allow-empty", "-m", "app")
    assert dte(app / "src/deep", "init")[0] == 0
    assert Project.open(app / "src/deep").repo == app and {s["id"]: s for s in setup.steps(app / "src/deep")[1]}["repository"]["detail"] == str(app)
    with pytest.raises(bootstrap.Refused, match="inside the repository"):
        bootstrap.create(app / "src/deep")


def test_the_screen_shows_the_folder_before_trust_and_leaves_home_alone(home, tmp_path, screen):
    new, before = home / "code/new", print_of(home)
    (tmp_path / "bin").mkdir()
    for name in ("claude", "herdr"):
        (tmp_path / "bin" / name).write_text("#!/bin/sh\necho 1.0\n"); (tmp_path / "bin" / name).chmod(0o755)
    s = screen("--repo", new, env={"DTE_COMMAND": json.dumps([sys.executable, "-P", "-m", "dte"]), "PYTHONPATH": str(ROOT), "PATH": f"{tmp_path}/bin:{os.environ['PATH']}"})
    s.until("Create the project here"); s.send("\r"); s.until("confirm"); s.send("y")
    s.until("Trust this repository", 20); time.sleep(1.5); s.send("\r")
    shown = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|[^\x21-\x7e]", "", s.until("go back", 10).decode(errors="replace"))      # without moves, frames and wrapping
    assert str(new) in shown and "confined" in shown
    s.send("y"); s.until("Which language", 20)
    assert policy.load(Project.open(new).state)["trusted"]["repo"] == str(new) and print_of(home) == before


# ---- what the real acceptance of rc1 found
def test_the_limit_is_offered_by_setup_and_names_whom_it_leaves_out(home):
    new = home / "code/new"
    dte(new, "new", str(new)); state = Project.open(new).state
    team.save(state, {"DEVELOPERS": {"provider": "codex", "fallback": [{"provider": "claude"}]}})
    chosen = (state / "team.json").read_bytes()
    step = {s["id"]: s for s in setup.steps(new)[1]}["budget"]
    assert step["state"] == "done" and "no limit" in step["detail"] and "codex" in step["detail"]
    code, out = dte(new, *step["actions"][0]["args"], "0.50")
    assert code == 0 and out.strip().split("\n")[-1].startswith("api_max_usd = 0.5: applies from the next")
    seen = setup.state(new)
    cost = {x["id"]: x["spending"] for x in seen["providers"]}
    assert "stops at US$ 0.5" in cost["claude"] and all("not measured" in c for n, c in cost.items() if n != "claude")
    assert (state / "team.json").read_bytes() == chosen                     # the limit, and looking, leave the team as it was


def test_the_last_line_says_what_was_done(home):
    new = home / "code/new"
    dte(new, "new", str(new))
    last = lambda *a: dte(new, *a)[1].strip().split("\n")[-1]
    assert last("team", "set", "CTO", "claude:opus", "--fallback", "codex") == "CTO is claude:opus, then codex (not by itself): from the next session it starts"
    assert last("team", "preset", "multi-provider") == "team preset: multi-provider" and "Claude in every role" in last("team", "clear")


def test_teams_belong_to_their_project(home):
    for name, model in (("a", "opus"), ("b", "haiku")):
        bootstrap.create(home / "code" / name); dte(home, "new", str(home / "code" / name))
        dte(home / "code" / name, "team", "set", "CTO", f"claude:{model}")
    assert [team.load(Project.open(home / "code" / n).state)["CTO"]["model"] for n in "ab"] == ["opus", "haiku"]


def test_a_worktree_or_submodule_of_the_repository_of_home_is_refused(home, tmp_path):
    git(home, "worktree", "add", "-q", "code/wt")
    git(tmp_path, "init", "-q", "lib"); git(tmp_path / "lib", "commit", "-q", "--allow-empty", "-m", "lib")
    git(home, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(tmp_path / "lib"), "code/sub")
    before = print_of(home)
    for where in (home / "code/wt", home / "code/sub"):
        for args in (("init",), ("trust",), ("setup", "trust"), ("setup", "commit"), ("new", "."), ("branch", "feature/x"), ("run", "do it")):
            code, out = dte(where, *args)
            assert code == 1 and "HOME" in out, (args, out)
        assert {s["id"]: s for s in setup.steps(where)[1]}["repository"]["actions"] == []
    assert dte(home / ".git", "new", ".")[0] == 1 and dte(home / ".git", "new", "inner")[0] == 1
    assert print_of(home) == before and not list((tmp_path / "state").rglob("project.json"))


def test_a_worktree_of_a_real_project_still_works(home):
    bootstrap.create(home / "code/app"); git(home / "code/app", "commit", "-q", "--allow-empty", "-m", "app")
    git(home / "code/app", "worktree", "add", "-q", "../app-two")
    assert dte(home / "code/app-two", "init")[0] == 0


def test_an_exported_git_dir_chooses_nothing(home, tmp_path):
    new, before = home / "code/new", print_of(home)
    for env in ({"GIT_DIR": str(home / ".git")}, {"GIT_DIR": str(home / ".git"), "GIT_WORK_TREE": str(new)}):
        for args in (("init",), ("trust",), ("setup", "trust")):
            code, out = dte(new, *args, **env)
            assert code == 1 and "HOME" in out, out
    assert dte(new, "new", ".", GIT_DIR=str(home / ".git"))[0] == 0
    assert Project.open(new).repo == new and print_of(home) == before


def test_nothing_started_by_dte_inherits_an_exported_repository(home, monkeypatch):
    from dte import cli
    monkeypatch.setenv("GIT_DIR", str(home / ".git")); monkeypatch.setenv("GIT_WORK_TREE", str(home)); monkeypatch.setenv("GIT_INDEX_FILE", "/x")
    monkeypatch.setattr(sys, "argv", ["dte", "status"]); monkeypatch.chdir(home)
    assert cli.main() == 1 and not {k for k in os.environ if k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}


@pytest.mark.parametrize("broken", [b"", b"gitdir: ", b"\xff\xfe", b"nonsense", b"gitdir: /nowhere"])
def test_a_broken_git_file_in_home_blocks_no_project(home, tmp_path, monkeypatch, broken):
    other = tmp_path / "other"; (other / "p").mkdir(parents=True); git(other / "p", "init", "-q"); git(other / "p", "commit", "-q", "--allow-empty", "-m", "p")
    (other / ".git").write_bytes(broken); monkeypatch.setenv("HOME", str(other))
    assert dte(other / "p", "init")[0] == 0


def test_home_as_a_linked_worktree_or_with_its_data_elsewhere(home, tmp_path, monkeypatch):
    other = tmp_path / "linked"
    git(home, "worktree", "add", "-q", str(other)); git(home, "worktree", "add", "-q", str(other / "two")); monkeypatch.setenv("HOME", str(other))
    for where in (other, other / "two", home):                               # itself, a sibling and the main checkout share one .git
        code, out = dte(where, "init")
        assert code == 1 and "HOME" in out, out
    apart = tmp_path / "apart"; apart.mkdir(); git(apart, "init", "-q", f"--separate-git-dir={apart}/.homegit"); monkeypatch.setenv("HOME", str(apart))
    assert dte(apart / ".homegit", "new", ".")[0] == 1 and not (apart / ".homegit/.git").exists()


def test_home_is_offered_no_repository_and_an_old_trust_can_be_taken_back(home, tmp_path, monkeypatch):
    p = Project.locate(home, ending=True); p.state.mkdir(parents=True)
    (p.state / "project.json").write_text(json.dumps({"repo": str(home), "roots": p.roots()}))
    (p.state / "policy.json").write_text(json.dumps({"trusted": {"repo": str(home), "at": 1}}))
    repository = lambda: {s["id"]: s for s in setup.steps(home)[1]}["repository"]
    assert [a["args"] for a in repository()["actions"]] == [["stop"], ["trust", "--revoke"]] and "--revoke" in dte(home, "init")[1]
    assert all(dte(home, *a["args"])[0] == 0 for a in repository()["actions"])
    assert [a["args"] for a in repository()["actions"]] == [["stop"]]
    plain = tmp_path / "plain"; plain.mkdir(); monkeypatch.setenv("HOME", str(plain))
    assert {s["id"]: s for s in setup.steps(plain)[1]}["repository"]["actions"] == []


@pytest.mark.parametrize("command", [("trust",), ("setup", "trust")])
def test_trust_in_a_terminal_shows_the_folder_and_asks(home, command):
    import pty
    new = home / "code/new"; dte(new, "new", ".")
    for typed, trusted in ((b"n\n", False), (b"\x04", False), (b"y\n", True)):
        master, slave = pty.openpty()
        os.write(master, typed)
        r = subprocess.run([sys.executable, "-P", "-m", "dte", *command], cwd=new, stdin=slave, capture_output=True, text=True, timeout=30, env={**os.environ, "PYTHONPATH": str(ROOT)})
        os.close(master); os.close(slave)
        assert str(new) in r.stdout and "Traceback" not in r.stderr and bool(policy.load(Project.open(new).state)["trusted"]) == trusted


def test_an_enabled_provider_without_a_team_is_named_as_not_covered(home):
    new = home / "code/new"; dte(new, "new", "."); dte(new, "provider", "enable", "codex")
    assert "Not covered: codex" in {s["id"]: s for s in setup.steps(new)[1]}["budget"]["detail"]
