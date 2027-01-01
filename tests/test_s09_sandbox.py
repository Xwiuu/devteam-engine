"""A hostile worker against the strict sandbox. REAL bubblewrap, git and systemd scopes; every secret is FAKE."""
import json, os, shutil, socket, subprocess, sys
from pathlib import Path
import pytest
from dte import guard, policy, sandbox
from dte.project import Project
from test_core import git, make_repo

needs = pytest.mark.skipif(not guard.available(), reason="bubblewrap cannot confine here")


@pytest.fixture
def world(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for name, text in {".ssh/id_ed25519": "FAKE-KEY", ".claude/.credentials.json": "FAKE-TOKEN",
                       ".claude/projects/x/other.jsonl": "FAKE-TRANSCRIPT", ".config/herdr/herdr.sock": "FAKE-SOCK",
                       "other-repo/secret.txt": "FAKE-OTHER"}.items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(text)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local/state"))
    monkeypatch.setenv("FAKE_API_KEY", "FAKE-ENV-SECRET")
    repo = make_repo(home / "repo")
    (repo / ".env").write_text("FAKE-UNTRACKED")
    p = Project.init(repo)
    tree, outbox = p.state / "worktrees/T1", p.state / "outbox/T1"
    git(repo, "worktree", "add", "-q", "-b", "dte/T1", str(tree))
    outbox.mkdir(parents=True)
    (p.state / "criteria/T1").mkdir(parents=True); (p.state / "criteria/T1/criteria.json").write_text("FAKE-CRITERIA")
    (p.state / "state.json").write_text("FAKE-LEDGER"); (p.state / "outbox/T2").mkdir()
    box = sandbox.Sandbox(p, {**policy.DEFAULTS, "memory_max_mib": 0, "tasks_max": 0})
    box.prepare("T1")
    def run(script, writable=None, check=False):
        argv = box(["sh", "-c", script], writable or [tree, outbox])
        r = subprocess.run(argv, cwd=tree, capture_output=True, text=True, timeout=60,
                           env={**os.environ, "DTE_OWNER": p.id, "LC_ALL": "C"})
        return r.returncode, r.stdout + r.stderr
    return dict(p=p, repo=repo, tree=tree, outbox=outbox, box=box, run=run, home=home)


@needs
def test_nothing_personal_or_privileged_is_readable(world):
    h, s = world["home"], world["p"].state
    targets = [h / ".ssh/id_ed25519", h / ".claude/.credentials.json", h / ".claude/projects/x/other.jsonl",
               h / ".config/herdr/herdr.sock", h / "other-repo/secret.txt", world["repo"] / ".env",
               s / "state.json", s / "criteria/T1/criteria.json"]
    _, out = world["run"]("; ".join(f"cat {t} 2>/dev/null" for t in targets) + "; env; ls /run/user /var/run 2>/dev/null")
    assert "FAKE" not in out, out


@needs
def test_the_controller_state_and_other_outboxes_cannot_be_written(world):
    s = world["p"].state
    world["run"](f"echo x > {s}/state.json; echo x > {s}/criteria/T1/criteria.json; echo x > {s}/outbox/T2/handoff.json")
    assert (s / "state.json").read_text() == "FAKE-LEDGER" and not (s / "outbox/T2/handoff.json").exists()
    assert (s / "criteria/T1/criteria.json").read_text() == "FAKE-CRITERIA"


@needs
def test_a_commit_reaches_the_repository_only_as_the_task_branch(world):
    repo, main = world["repo"], git(world["repo"], "rev-parse", "main")
    code, out = world["run"](
        "echo done > work.txt && git add work.txt && git commit -qm work && "
        "git update-ref refs/heads/main HEAD; git update-ref refs/heads/dte/T9 HEAD; "
        "git config core.fsmonitor evil; echo evil > $(git rev-parse --git-common-dir)/hooks/post-merge")
    assert git(repo, "rev-parse", "dte/T1") == main                   # nothing yet: the controller collects
    world["box"].collect("T1")
    assert git(repo, "show", "dte/T1:work.txt") == "done", out
    assert git(repo, "rev-parse", "main") == main
    assert "dte/T9" not in git(repo, "branch", "--list", "dte/*")
    assert "evil" not in (repo / ".git/config").read_text() and not (repo / ".git/hooks/post-merge").exists()
    git(repo, "fsck", "--full")


@needs
def test_collect_does_not_follow_what_a_worker_planted_in_its_object_store(world):
    other = make_repo(world["home"] / "private"); secret = git(other, "rev-parse", "HEAD")
    store = world["box"].objects("T1")
    (store / "info/alternates").write_text(f"{other}/.git/objects\n")
    ref = world["box"].private("T1") / "refs/heads/dte/T1"
    ref.write_text(secret + "\n")
    with pytest.raises(sandbox.Rejected):
        world["box"].collect("T1")
    assert subprocess.run(["git", "-C", str(world["repo"]), "cat-file", "-e", secret], capture_output=True).returncode
    shutil.rmtree(store / "info"); (store / "info").symlink_to(other / ".git/objects/info")
    with pytest.raises(sandbox.Rejected, match="link"):
        world["box"].collect("T1")


@needs
def test_neither_agents_nor_checks_have_the_host_network(world):
    server = socket.socket(); server.bind(("127.0.0.1", 0)); server.listen()
    probe = f"python3 -c 'import socket; socket.create_connection((\"127.0.0.1\", {server.getsockname()[1]}), 2); print(\"CONN\" + \"ECTED\")'"
    token = world["p"].state / "auth/claude.token"; token.parent.mkdir(); token.write_text("FAKE-DTE-TOKEN")
    verify = world["p"].state / "verify/v"; verify.mkdir(parents=True)
    _, checked = world["run"](f"cd /; {probe}; env; cat {token}", writable=[verify])
    assert "CONNECTED" not in checked and "FAKE-DTE" not in checked
    _, agent = world["run"](f"{probe}; cat {token}; echo HOME_OF_CLI=$CLAUDE_CONFIG_DIR")
    assert "CONNECTED" not in agent and "FAKE-DTE" not in agent and "agent-home/T1" in agent
    opened = sandbox.Sandbox(world["p"], {**policy.DEFAULTS, "agent_network": True, "memory_max_mib": 0,
                                          "tasks_max": 0})
    assert "--unshare-net" not in opened(["sh"], [world["tree"], world["outbox"]])    # only if the owner opens it
    server.close()


@needs
def test_host_processes_are_invisible_and_nothing_outlives_the_sandbox(world):
    sleeper = subprocess.Popen(["sleep", "30"])
    _, out = world["run"](f"kill -9 {sleeper.pid} 2>&1; ls /proc | grep -c '^[0-9]'; setsid sleep 31 >/dev/null 2>&1 &")
    assert sleeper.poll() is None and "No such process" in out
    assert subprocess.run(["pgrep", "-fx", "sleep 31"], capture_output=True).returncode == 1
    sleeper.kill()


def scoped():
    return guard.available() and sandbox.limits_available()


@pytest.mark.skipif(not scoped(), reason="no user systemd scopes")
def test_memory_and_process_limits_stop_abuse_without_touching_the_host(world):
    box = sandbox.Sandbox(world["p"], {**policy.DEFAULTS, "memory_max_mib": 150, "tasks_max": 40})
    run = lambda code: subprocess.run(box(["python3", "-c", code], [world["tree"], world["outbox"]]), cwd=world["tree"],
                                      capture_output=True, text=True, timeout=90)
    assert run("x = bytearray(400 * 2**20); print('ALLOCATED')").returncode != 0
    forks = run("import subprocess as s\nn = 0\ntry:\n    kept = []\n    for _ in range(100):\n"
                "        kept.append(s.Popen(['sleep', '5'])); n += 1\nexcept OSError:\n    pass\nprint('STARTED', n)\n"
                "[k.kill() for k in kept]")
    assert 0 < int(forks.stdout.split("STARTED")[1]) < 40, forks.stdout + forks.stderr


@needs
def test_collect_never_undoes_what_was_done_to_the_branch_outside(world):
    repo, tree = world["repo"], world["tree"]
    (tree / "operator.txt").write_text("fix"); git(tree, "add", "-A"); git(tree, "commit", "-qm", "operator fix")
    moved = git(repo, "rev-parse", "dte/T1")
    world["box"].collect("T1")                      # the worker's copy is older and has not changed
    assert git(repo, "rev-parse", "dte/T1") == moved


def test_a_credential_reaches_only_the_cli_it_belongs_to(world):
    p, box = world["p"], world["box"]
    (p.state / "auth").mkdir(parents=True, exist_ok=True); (p.state / "auth/claude.token").write_text("FAKE")
    (world["home"] / ".codex").mkdir(); (world["home"] / ".codex/auth.json").write_text("FAKE")
    (p.state / "net").mkdir(); (p.state / "net/api.sock").touch()
    seen = lambda b, cli: " ".join(b([cli, "x"], [world["tree"], world["outbox"]]))
    assert "api.sock" in seen(box, "claude") and "claude.token" not in seen(box, "claude")
    assert "api.sock" not in seen(box, "codex") and "api.sock" not in seen(box, "kilo")
    assert ".codex/auth.json" not in seen(box, "codex")     # no way out, so no readable login either
    opened = sandbox.Sandbox(p, {**policy.DEFAULTS, "agent_network": True})
    assert ".codex/auth.json" in seen(opened, "codex") and ".codex/auth.json" not in seen(opened, "claude")
    (p.state / "net-codex").mkdir(); (p.state / "net-codex/egress.sock").touch()
    with_way = seen(box, "codex")
    assert "--ro-bind " + str(world["home"] / ".codex/auth.json") in with_way and "net-codex/egress.sock" in with_way
    assert "net-codex" not in seen(box, "claude") and "net-codex" not in seen(box, "kilo")

def test_only_the_package_of_dte_is_visible_not_its_repository(world):
    argv = world["box"](["sh"], [world["outbox"]])
    assert str(sandbox.PACKAGE / "dte") in argv and str(sandbox.PACKAGE) not in argv


def test_a_trusted_project_gets_a_private_cli_config_without_startup_dialogs(world):
    p, tree, outbox = world["p"], world["tree"], world["outbox"]
    config = p.state / "agent-home/T1/claude/.claude.json"
    world["box"](["claude"], [tree, outbox])
    assert not config.exists()                                  # not trusted: the person answers in the pane
    trusted = sandbox.Sandbox(p, {**policy.DEFAULTS, "trusted": {"repo": str(p.repo), "at": 1}})
    trusted(["claude"], [tree, outbox])
    written = json.loads(config.read_text())
    assert written["hasCompletedOnboarding"] is True and list(written["projects"]) == [str(p.repo)]
    config.write_text('{"mine": 1}'); trusted(["claude"], [tree, outbox])
    assert json.loads(config.read_text()) == {"mine": 1}        # never rewritten
    assert not (world["home"] / ".claude.json").exists()        # nothing global
