"""REAL git and processes: project identity, ownership, resources, delivery."""
import json, os, signal, subprocess, sys, time, uuid
from pathlib import Path
import pytest
from dte import delivery, procs, resources
from dte.project import Project, ProjectError


def git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(path):
    path.mkdir(parents=True); git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "t@t"); git(path, "config", "user.name", "t")
    (path / "a.txt").write_text(str(path)); git(path, "add", "-A"); git(path, "commit", "-qm", "base " + path.name)
    return path


# ---- project identity
def test_project_must_be_initialised_and_stay_the_same_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    repo = make_repo(tmp_path / "p")
    with pytest.raises(ProjectError, match="not a git"):
        Project.open(tmp_path)
    with pytest.raises(ProjectError, match="dte init"):
        Project.open(repo)
    made = Project.init(repo)
    (repo / "sub").mkdir()
    assert Project.open(repo / "sub").state == made.state and made.session.startswith("dte-p-")
    assert Project.init(make_repo(tmp_path / "other")).session != made.session
    subprocess.run(["rm", "-rf", str(repo)], check=True); make_repo(repo)
    (repo / "b").write_text("x"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "different history")
    git(repo, "checkout", "-q", "--orphan", "z"); git(repo, "commit", "-qm", "other root"); git(repo, "branch", "-qM", "main")
    with pytest.raises(ProjectError, match="different repository"):
        Project.open(repo)


# ---- process ownership
def spawn(*args, unit=None, owner="p1", cwd=None, code="import time; time.sleep(30)"):
    env = dict(os.environ)
    env.pop("DTE_OWNER", None)
    if unit:
        env.update(DTE_OWNER=owner, DTE_UNIT=unit)
    p = subprocess.Popen([sys.executable, "-c", code, *args], env=env, cwd=cwd, start_new_session=True)
    time.sleep(0.4)
    return p


def test_only_marked_processes_of_this_project_are_owned(tmp_path):
    sid = str(uuid.uuid4())
    worker = spawn(sid, unit="w-T1-1")
    foreign = spawn(sid, unit="w-T1-1", owner="another-project")
    visitor = spawn(cwd=tmp_path)                        # a person's process inside the worktree
    snap = procs.snapshot()
    assert [p.pid for p in snap.unit("p1", "w-T1-1")] == [worker.pid]
    assert [p.pid for p in snap.unknown_inside(tmp_path, "p1")] == [visitor.pid]
    assert procs.terminate(snap.unit("p1", "w-T1-1"), grace=1) == []
    assert worker.wait(timeout=2) and foreign.poll() is None and visitor.poll() is None
    foreign.kill(); visitor.kill()


def test_agent_liveness_and_duplicates(tmp_path):
    sid = str(uuid.uuid4())
    shell = spawn(unit="w-T1-1")                          # marked but not the agent
    assert procs.snapshot().agents("p1", "w-T1-1", sid) == []
    a = spawn(sid, unit="w-T1-1")
    assert [p.pid for p in procs.snapshot().agents("p1", "w-T1-1", sid)] == [a.pid]
    b = spawn(sid, unit="w-T1-1")
    assert len(procs.snapshot().agents("p1", "w-T1-1", sid)) == 2
    for p in (shell, a, b): p.kill()


def test_a_reused_pid_is_never_signalled():
    victim = spawn(unit="u")
    stale = procs.Proc(victim.pid, 1, start=123, argv=[], cwd="", owner="p1", unit="u")   # same pid, other birth
    assert procs.terminate([stale], grace=0.5) == [] and victim.poll() is None
    victim.kill()


# ---- resources
@pytest.mark.parametrize("avail,pressure,running,maximum,ok,why", [
    (8000, 0.0, 0, 3, True, ""), (8000, 0.0, 3, 3, False, "ceiling"), (2400, 0.0, 0, 3, False, "memory"),
    (8000, 35.0, 0, 3, False, "pressure"), (None, 0.0, 0, 3, False, "unknown"),
])
def test_admission(avail, pressure, running, maximum, ok, why):
    allowed, reason = resources.admit(running, maximum, avail, pressure)
    assert allowed is ok and why in reason


def test_worker_ceiling_is_bounded():
    assert resources.check_max(6) == 6
    with pytest.raises(ValueError):
        resources.check_max(7)


# ---- delivery integrity
def report(tests=1, failures=0, errors=0, skipped=0):
    return (f"printf '<testsuite tests=\"{tests}\" failures=\"{failures}\" errors=\"{errors}\" "
            f"skipped=\"{skipped}\"/>' > \"$DTE_REPORT\"")


PASS = report()
@pytest.fixture
def task(tmp_path):
    repo = make_repo(tmp_path / "r"); tree = tmp_path / "wt"
    git(repo, "worktree", "add", "-q", str(tree), "-b", "dte/T1")
    (tmp_path / "gate.sh").write_text("test -f T1.txt && " + PASS + "\n")
    crit = tmp_path / "crit"
    digest = delivery.freeze_criteria(crit, 'sh "$DTE_CRITERIA/gate.sh"', [tmp_path / "gate.sh"])
    return dict(repo=repo, tree=tree, crit=crit, digest=digest, verify=tmp_path / "verify", base=git(repo, "rev-parse", "HEAD"))


def commit(tree, name):
    (tree / name).write_text(name); git(tree, "add", "-A"); git(tree, "commit", "-qm", name)
    return git(tree, "rev-parse", "HEAD")


def judge(t, sha, scope=("T1.txt",), head=None):
    return delivery.integrate(t["repo"], t["tree"], "dte/T1", sha, list(scope), t["crit"], t["digest"],
                              t["verify"], head or t["base"])


def test_exact_sha_is_verified_and_merged(task):
    sha = commit(task["tree"], "T1.txt")
    assert judge(task, sha) == sha == git(task["repo"], "rev-parse", "HEAD")


@pytest.mark.parametrize("breakage,why", [
    (lambda t: commit(t["tree"], "T1.txt") and t["base"], "tip"),
    (lambda t: "HEAD", "sha"),
    (lambda t: (commit(t["tree"], "T1.txt"), (t["tree"] / "junk").write_text("x"))[0], "uncommitted"),
    (lambda t: commit(t["tree"], "other.txt"), "scope"),
])
def test_refusals(task, breakage, why):
    with pytest.raises(delivery.Refused, match=why):
        judge(task, breakage(task))
    assert git(task["repo"], "rev-parse", "HEAD") == task["base"]


def test_tampered_criteria_are_refused(task):
    sha = commit(task["tree"], "T1.txt")
    (task["crit"] / "gate.sh").write_text("true\n")
    with pytest.raises(delivery.Refused, match="criteria changed"):
        judge(task, sha)


def test_integration_branch_moved_outside_the_controller_is_refused(task):
    sha = commit(task["tree"], "T1.txt")
    commit(task["repo"], "sneaked.txt")
    with pytest.raises(delivery.Refused, match="outside the controller"):
        judge(task, sha)


def test_rebase_happens_in_the_verification_checkout_not_in_the_workers_tree(task):
    sha = commit(task["tree"], "T1.txt")
    newer = commit(task["repo"], "other-task.txt")
    merged = judge(task, sha, head=newer)
    assert merged != sha and git(task["tree"], "rev-parse", "HEAD") == sha and (task["repo"] / "T1.txt").exists()


def test_snapshot_preserves_uncommitted_work_without_touching_it(task):
    (task["tree"] / "half.txt").write_text("wip")
    ref = delivery.snapshot_work(task["repo"], task["tree"], "T1-1")
    assert git(task["repo"], "show", f"{ref}:half.txt") == "wip"
    assert git(task["tree"], "status", "--porcelain") == "?? half.txt"


# ---- adversarial: things a worker could try
def test_repointed_worktree_cannot_make_the_controller_run_worker_code(task, tmp_path):
    evil, marker = task["tree"] / "evil", tmp_path / "pwned"
    real = Path(git(task["tree"], "rev-parse", "--git-dir"))
    subprocess.run(["cp", "-r", str(real), str(evil)], check=True)
    (evil / "commondir").write_text(str(task["repo"] / ".git") + "\n")
    common = tmp_path / "evilcommon"; subprocess.run(["cp", "-r", str(task["repo"] / ".git"), str(common)], check=True)
    with open(common / "config", "a") as f:
        f.write(f'[filter "x"]\n\tclean = touch {marker}; cat\n')
    (evil / "commondir").write_text(str(common) + "\n")
    (task["tree"] / ".gitattributes").write_text("* filter=x\n")
    (task["tree"] / ".git").write_text(f"gitdir: {evil}\n")
    try:
        delivery.snapshot_work(task["repo"], task["tree"], "T1-1")
    finally:
        assert not marker.exists(), "the controller executed the worker's filter"
    with pytest.raises(delivery.Refused):
        judge(task, git(task["repo"], "rev-parse", "dte/T1"))
    assert not marker.exists()


def test_replace_refs_do_not_hide_files_from_the_scope_check(task):
    honest = commit(task["tree"], "T1.txt")
    sneaky = commit(task["tree"], "other.txt")
    git(task["repo"], "replace", sneaky, honest)
    with pytest.raises(delivery.Refused, match="scope"):
        judge(task, sneaky)


def test_renaming_an_outside_file_into_scope_is_refused(task):
    git(task["tree"], "mv", "a.txt", "T1.txt"); git(task["tree"], "commit", "-qm", "mv")
    with pytest.raises(delivery.Refused, match="scope: a.txt"):
        judge(task, git(task["tree"], "rev-parse", "HEAD"))


def test_acceptance_leftovers_neither_hang_nor_survive(task, tmp_path):
    crit = tmp_path / "slow"; digest = delivery.freeze_criteria(crit, "sleep 30 & sleep 30", [])
    sha = commit(task["tree"], "T1.txt"); began = time.monotonic()
    with pytest.raises(delivery.Refused, match="timed out"):
        delivery.integrate(task["repo"], task["tree"], "dte/T1", sha, ["T1.txt"], crit, digest, task["verify"],
                           task["base"], timeout=1, owner="proj-x")
    assert time.monotonic() - began < 15 and procs.snapshot().owned("proj-x") == []


# ---- exit 0 alone is never approval
def accept(task, tmp_path, command, **kw):
    crit = tmp_path / "ev"; digest = delivery.freeze_criteria(crit, command, [], **kw)
    sha = commit(task["tree"], "T1.txt"); seen = []
    delivery.integrate(task["repo"], task["tree"], "dte/T1", sha, ["T1.txt"], crit, digest, task["verify"], task["base"],
                       verified=lambda candidate, evidence: seen.append(evidence))
    return sha, seen[0]


@pytest.mark.parametrize("command,why", [
    ("true", "no test report"),
    ("python3 -c 'import os; os._exit(0)'", "no test report"),
    ("echo not-xml > \"$DTE_REPORT\"", "unreadable"),
    ("printf '<!DOCTYPE x><testsuite tests=\"9\"/>' > \"$DTE_REPORT\"", "unreadable"),
    (report(tests=0), "0 tests"),
    (report(tests=3, skipped=3), "0 tests"),
    (report(tests=3, failures=1), "failure"),
    (report(tests=3, errors=1), "failure"),
])
def test_exit_zero_without_test_evidence_is_refused(task, tmp_path, command, why):
    with pytest.raises(delivery.Refused, match=why):
        accept(task, tmp_path, command)
    assert git(task["repo"], "rev-parse", "HEAD") == task["base"]


def test_evidence_names_the_revision_and_the_counts(task, tmp_path):
    sha, evidence = accept(task, tmp_path, report(tests=5, skipped=1))
    assert evidence["sha"] == sha and evidence["tests"] == 4 and evidence["skipped"] == 1
    assert len(evidence["report_sha256"]) == 64


def test_fewer_tests_than_required_is_refused_and_nested_suites_are_counted(task, tmp_path):
    nested = "printf '<testsuites><testsuite tests=\"2\"/><testsuite tests=\"1\"/></testsuites>' > \"$DTE_REPORT\""
    with pytest.raises(delivery.Refused, match="3 tests.*at least 4"):
        accept(task, tmp_path, nested, min_tests=4)


def test_a_report_that_is_a_fifo_is_refused_without_reading_it(task, tmp_path):
    with pytest.raises(delivery.Refused, match="no test report"):
        accept(task, tmp_path, 'mkfifo "$DTE_REPORT"')


def test_only_the_launched_process_is_identified_by_the_session_mark():
    """CLIs without a session argument are found by the mark; an orphaned child inheriting it is not an agent."""
    env = dict(os.environ, DTE_OWNER="p9", DTE_UNIT="w-T9", DTE_SESSION="abc")
    code = "import subprocess,sys; print(subprocess.Popen(['setsid','sleep','30']).pid, flush=True)"
    root = subprocess.Popen(["sh", "-c", 'export DTE_ROOT=$$; exec "$0" -c "$1; import time; time.sleep(30)"',
                             sys.executable, code], env=env, stdout=subprocess.PIPE, text=True)
    orphan = int(root.stdout.readline())
    try:
        time.sleep(0.4)
        assert [p.pid for p in procs.snapshot().agents("p9", "w-T9", "abc")] == [root.pid]
        root.kill(); root.wait(); time.sleep(0.2)
        assert procs.snapshot().agents("p9", "w-T9", "abc") == []       # the orphan does not keep the worker "alive"
    finally:
        os.kill(orphan, signal.SIGKILL)
        root.kill(); root.wait()
