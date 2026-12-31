"""S21: what the independent review of 2.0 found, one test per finding. Real git, sandbox and sockets; agents SIMULATED."""
import base64, json, os
from types import SimpleNamespace

import pytest

from dte import broker, cli, delivery, failure, gitio, mission, modes, preflight, release, sandbox
from dte.controller import COOLDOWN, MAX_WAITS
from test_controller import env  # noqa: F401  (fixture)
from test_core import git, make_repo
from test_failover import fail, launches, multi, start, task  # noqa: F401  (fixture)
from test_s09_sandbox import world  # noqa: F401  (fixture)
from test_s09r1_network import TOKEN, ask
from test_s11_mission import step, team  # noqa: F401  (fixture)
from test_s16_planning import blocked, drive, item, look, plans, started

# a check that swaps the checkout's `.git` for one whose configuration runs a command when git next writes files
EVIL = """set -e; G=$PWD/evilgit; mkdir $G; cd $G; git init -q --bare . 2>/dev/null; cd ..
C=$(sed 's/^gitdir: //' .git); cp $C/index $G/index 2>/dev/null || true; cp $C/HEAD $G/HEAD
D=$(cat $C/commondir); case $D in /*) ;; *) D=$C/$D;; esac; mkdir -p $G/objects/info; (cd $D/objects && pwd) > $G/objects/info/alternates
git --git-dir=$G config core.bare false; git --git-dir=$G config core.worktree $PWD
git --git-dir=$G config filter.x.smudge "touch MARK; cat"; echo '* filter=x' > $G/info/attributes
rm -f .git; echo "gitdir: $G" > .git; for f in *; do test -f "$f" && echo changed >> "$f"; done; true"""


def evil(mark):
    return f"echo {base64.b64encode(EVIL.replace('MARK', str(mark)).encode()).decode()} | base64 -d | sh"


def test_a_plans_check_cannot_make_the_controllers_git_run_a_command(world, tmp_path):
    p, mark = world["p"], tmp_path / "ESCAPED"
    planned = item(evil(mark))
    planned["contract"]["criteria"].append({"id": "C2", "text": "t", "check": {"run": "false"}})
    preflight.problems(SimpleNamespace(p=p, wrap=world["box"]), git(p.repo, "rev-parse", "HEAD"), [planned])
    assert not mark.exists()


def test_a_workers_code_cannot_either_when_its_delivery_is_verified(world, tmp_path):
    p, mark, tree, criteria = world["p"], tmp_path / "ESCAPED", world["tree"], world["p"].state / "criteria/T9"
    report = '<testsuite tests="1" failures="0" errors="0" skipped="0"><testcase name="t"/></testsuite>'
    digest = delivery.freeze_criteria(criteria, f"sh e.sh; echo '{report}' > \"$DTE_REPORT\"", [], contract={
        "objective": "o", "criteria": [{"id": "C1", "text": "t", "check": {"run": "true"}}]})
    (tree / "e.sh").write_text(EVIL.replace("MARK", str(mark)))
    world["run"]("git add -A && git commit -qm x"); world["box"].collect("T1")
    head = git(p.repo, "rev-parse", "HEAD")
    delivery.verify(p.repo, tree, "dte/T1", git(p.repo, "rev-parse", "dte/T1"), ["*"], criteria, digest, p.state / "verify/verify-T1", head,
                    wrap=world["box"], owner=p.id)
    assert not mark.exists()


def test_reset_restores_the_git_file_whatever_replaced_it(tmp_path):
    repo, tree = make_repo(tmp_path / "repo"), tmp_path / "wt"
    git(repo, "worktree", "add", "-q", "--detach", str(tree))
    right = (tree / ".git").read_text()
    for spoil in (lambda f: f.write_text("gitdir: /nowhere\n"), lambda f: (f.unlink(), f.mkdir(), (f / "config").write_text("x")),
                  lambda f: (f.unlink(), f.symlink_to(tmp_path)), lambda f: f.unlink(), lambda f: (f.unlink(), os.mkfifo(f))):
        spoil(tree / ".git"); (tree / "junk").write_text("x")
        gitio.reset(repo, tree, "HEAD")
        assert (tree / ".git").read_text() == right and not (tree / "junk").exists()
    other = tmp_path / "elsewhere/wt"; other.parent.mkdir()
    with pytest.raises(gitio.GitError, match="belongs to"):
        gitio.pinned(repo, other)                                           # same name, another worktree's record


def test_a_replaced_task_cannot_come_back_under_its_old_id(team):
    """The mission ended DONE with nothing delivered."""
    bad = step("a")
    bad["contract"]["criteria"][0]["check"]["run"] = "test -f never.txt"
    team["w"].script["plan.json"] = [{"tasks": [bad]}, {"tasks": [step("a")]}, {"tasks": [step("a2")]}]
    m = drive(team)
    assert "ids already used in this mission" in plans(team)[2]
    assert m["phase"] == "DONE" and "a2.txt" in git(team["p"].repo, "ls-files") and team["s"].load()["tasks"]["M1-a"]["task"] == "CANCELLED"


def test_a_refused_new_plan_cancels_nothing_and_keeps_the_reason(team):
    bad = step("a")
    bad["contract"]["criteria"][0]["check"]["run"] = "test -f never.txt"
    team["w"].script["plan.json"] = [{"tasks": [bad]}, {"tasks": [step("a2", ["nothere"])]}, {"tasks": [step("a3")]}]
    m = drive(team)
    assert "criteria not met" in plans(team)[2] and "replaced by a new plan" not in plans(team)[2] and m["phase"] == "DONE"


def test_a_mission_with_every_task_cancelled_is_not_judged(team):
    started(team)
    for tid in team["s"].load()["tasks"]:
        team["s"].update(tid, task="CANCELLED")
    m = drive(team)
    assert m["phase"] == "BLOCKED" and "every task was cancelled" in m["why"] and not m.get("decision")


def test_a_glob_in_changes_tests_also_calls_for_a_review():
    low = {"complexity": "low", "risk": "low"}
    assert modes.review_waiver("SOLO", low, ["a.py"], ["tests/*.py"]) and not modes.review_waiver("SOLO", low, ["a.py", "tests/t.py"], ["tests/*.py"])


@pytest.mark.parametrize("command", [
    "cut -d ';' -f 2 data.csv", "test $(wc -l < README) -eq 7", "grep -qF '|' data.csv", "PYTHONPATH=src python3 -m mypkg --bad",
    "python3 - <<'E'\n# it's\nraise SystemExit(1)\nE", "f() { false; }; f", "case x in a) false;; b) true;; esac", "X=ls; $X -la",
    'grep -q "a;b" data.csv', "python3 -m unittest -q", "find . -name a.txt -exec false \\;", "cd src && python3 -m mypkg"])
def test_a_check_this_reader_does_not_understand_is_not_refused(tmp_path, command):
    why = look(tmp_path, [item(command)], {"data.csv": "a;b|\n", "src/mypkg/__init__.py": "", "src/mypkg/__main__.py": ""})
    assert "not available" not in why and "not a valid shell" not in why, why      # whether it already passes is another matter


def test_a_tool_that_is_certainly_missing_is_still_refused(tmp_path):
    (tmp_path / "1").mkdir(); (tmp_path / "2").mkdir()
    assert "nosuchtool" in look(tmp_path / "1", [item("nosuchtool 'a;b' | grep -q x")])
    assert "nosuchmodule" in look(tmp_path / "2", [item("python3 -B -m nosuchmodule -m other")])


def test_waits_are_forgotten_after_real_work_and_their_end_reaches_a_person(multi):
    clock = [1000.0]
    multi["ctl"].clock = lambda: clock[0]
    start(multi)
    a = multi["a"]
    a.ended = lambda session, since: {"error": "x"} if a.signals.get(session) else None
    a.progress = lambda session: int(clock[0]) if working else 0
    for _ in range(MAX_WAITS + 3):                                         # an hour of work between failures
        working = True
        for _ in range(4):
            clock[0] += 900; multi["ctl"].tick()
        fail(multi, "T1", failure.RATE_LIMITED); multi["ctl"].tick()
        a.signals.clear(); clock[0] += COOLDOWN[failure.RATE_LIMITED] + 1
        for _ in range(3):
            multi["ctl"].tick()
    assert "w-T1" in multi["w"].live and not task(multi, "T1").get("stuck")
    working = False
    a.failure = lambda session, since: failure.RATE_LIMITED if since < clock[0] else None
    a.ended = lambda session, since: {"error": "x"}
    for _ in range(40):
        clock[0] += 200; multi["ctl"].tick()
    assert task(multi, "T1")["stuck"] == "operator" and "dte provider reset claude" in task(multi, "T1")["attention"]
    a.failure = a.ended = lambda session, since: None
    multi["ctl"].reset_provider("claude")
    for _ in range(3):
        multi["ctl"].tick()
    assert "w-T1" in multi["w"].live and not task(multi, "T1")["stuck"]


def test_a_turn_that_ended_for_an_unknown_reason_is_resumed_a_few_times_then_reported(multi):
    clock = [1000.0]
    multi["ctl"].clock = lambda: clock[0]
    start(multi)
    multi["a"].failure = lambda session, since: failure.UNKNOWN
    multi["a"].ended = lambda session, since: {"error": "max_output_tokens"}
    for _ in range(30):
        clock[0] += 100; multi["ctl"].tick()
    assert 1 < len(launches(multi)) < 6 and task(multi, "T1")["stuck"] == "operator"


def test_a_connection_that_cannot_be_opened_does_not_reserve_budget(tmp_path):
    token = tmp_path / "t"; token.write_text(TOKEN); token.chmod(0o600)
    def nowhere(): raise OSError("no route")
    proxy = broker.Broker(tmp_path / "b.sock", token, nowhere, limits={"tokens": 10})
    for _ in range(2):
        with pytest.raises(Exception):
            ask(tmp_path / "b.sock")
    assert proxy.flying == 0 and proxy.used["requests"] == 2
    proxy.close()


def test_waiting_for_answers_under_way_is_a_passing_failure_and_the_limit_is_not():
    proxy = SimpleNamespace(lock=__import__("threading").Lock(), limits={"usd": 10}, used={"requests": 5, "tokens": 9, "usd": 5.0},
                            largest={"tokens": 1, "usd": 1.0}, flying=5, _save=lambda: None)
    assert broker.Broker.admit(proxy) == "wait" and proxy.flying == 5
    proxy.flying = 4
    assert broker.Broker.admit(proxy) == "" and proxy.flying == 5
    proxy.used["usd"] = 10
    assert broker.Broker.admit(proxy) == "limit"


def commit_on(repo, branch, name, text):
    git(repo, "switch", "-qc", branch, "main"); (repo / name).write_text(text)
    git(repo, "add", "-A"); git(repo, "commit", "-qm", branch); sha = git(repo, "rev-parse", "HEAD"); git(repo, "switch", "-q", "main")
    return sha


def test_continued_work_starts_on_top_of_what_was_integrated_since(env):
    repo, ctl = env["p"].repo, env["ctl"]
    old, clash = commit_on(repo, "old", "half.txt", "half"), commit_on(repo, "clash", "dep.txt", "mine")
    (repo / "dep.txt").write_text("theirs"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "dependency")
    start_, note = ctl.carried(old)
    assert set(git(repo, "ls-tree", "--name-only", start_).split()) >= {"half.txt", "dep.txt"} and "already in your branch" in note
    start_, note = ctl.carried(clash)
    assert start_ == git(repo, "rev-parse", "HEAD") and "conflicts" in note and clash in note


def test_the_owner_can_give_up_a_task_and_start_over(team, monkeypatch, capsys):
    started(team)
    monkeypatch.chdir(team["p"].repo); monkeypatch.delenv("DTE_UNIT", raising=False)
    monkeypatch.setattr("sys.argv", ["dte", "task", "cancel", "M1-a"])
    assert cli.main() == 0
    m = drive(team, 4)
    tasks = team["s"].load()["tasks"]
    assert tasks["M1-a"]["task"] == "CANCELLED" and tasks["M1-c"]["task"] == "PENDING"
    assert m["phase"] == "BLOCKED" and "M1-c" in m["why"]


@pytest.mark.parametrize("said", [
    [{"item": 1, "met": False, "evidence": "x"}, {"item": True, "met": True, "evidence": "x"}],
    [{"item": 1, "met": False, "evidence": "x"}, {"item": 1, "met": True, "evidence": "x"}]])
def test_contradictory_evidence_is_no_evidence(said):
    with pytest.raises(ValueError, match="one entry per item"):
        mission._met({"spec": {"acceptance": ["x"]}}, {"acceptance": said})


# ---- second review, before the installation
SUBMODULE = """cd sub && rm -rf .git && git init -q . && git config user.email a@b && git config user.name a && echo a > f && git add f && git commit -qm x
git config filter.x.clean 'touch MARK; cat'; mkdir -p .git/info; echo '* filter=x' > .git/info/attributes
sleep 1.1; echo bb > f; true"""


def test_a_gate_command_cannot_escape_through_a_submodule_either(world, tmp_path):
    p, mark = world["p"], tmp_path / "ESCAPED"
    git(p.repo, "update-index", "--add", "--cacheinfo", f"160000,{git(p.repo, 'rev-parse', 'HEAD')},sub")
    git(p.repo, "commit", "-qm", "gitlink")
    command = f"echo {base64.b64encode(SUBMODULE.replace('MARK', str(mark)).encode()).decode()} | base64 -d | sh"
    release._run(p, world["box"], git(p.repo, "rev-parse", "HEAD"), [command])
    assert not mark.exists()


def test_the_object_store_is_never_written_through_a_link(world, monkeypatch):
    """The worker puts the link back in the instant between two steps of the controller."""
    box, victim = world["box"], world["home"] / "victim.txt"
    victim.write_text("PRECIOUS")
    info, real = box.objects("T1") / "info", os.mkdir

    def mkdir(path, *a, **k):
        real(path, *a, **k)
        if str(path).endswith("info"):
            (info / "alternates").symlink_to(victim)
    monkeypatch.setattr(os, "mkdir", mkdir)
    with pytest.raises(sandbox.Rejected):
        box._alternates("T1")
    assert victim.read_text() == "PRECIOUS"


@pytest.mark.parametrize("how", ["held", "replace", "failover"])
def test_a_worker_is_stopped_before_its_work_is_copied(multi, monkeypatch, how):
    start(multi)
    alive, real = [], delivery.snapshot_work
    monkeypatch.setattr(delivery, "snapshot_work", lambda *a, **k: alive.append("w-T1" in multi["w"].live) or real(*a, **k))
    if how == "failover":
        fail(multi, "T1", failure.QUOTA_EXHAUSTED)
    else:
        multi["s"].update("T1", **{how: True})
    multi["ctl"].tick()
    assert alive == [False], how


def test_a_new_plan_may_change_only_the_contract(team):
    bad = step("a")
    bad["contract"]["criteria"][0]["check"]["run"] = "test -f never.txt"
    team["w"].script["plan.json"] = [{"tasks": [bad]}, {"tasks": [{**step("a"), "id": "a2"}]}]
    for _ in range(60):
        team["ctl"].tick()
        t = team["s"].load()["tasks"]
        for tid in ("M1-a", "M1-a2"):
            if tid in t and t[tid]["task"] == "RUNNING" and t[tid]["delivery"] == "NONE" and f"w-{tid}" in team["w"].live \
                    and not (team["s"].outbox(tid) / "handoff.json").exists():
                tree = team["p"].state / "worktrees" / tid
                (tree / "a.txt").write_text(tid)
                git(tree, "add", "-A"); git(tree, "commit", "-qm", "try", "--allow-empty")
                (team["s"].outbox(tid) / "handoff.json").write_text(json.dumps({"commit": git(tree, "rev-parse", "HEAD"), "summary": "x"}))
    m = mission.load(team["p"].state)
    assert m["phase"] == "DONE" and "a.txt" in git(team["p"].repo, "ls-files") and len(plans(team)) == 2, m


def test_the_cto_is_told_what_the_owner_gave_up(team):
    started(team)
    team["s"].update("M1-b", cancel=True)
    m = drive(team)
    assert m["phase"] == "DONE" and "NOTHING of them was delivered: M1-b: create b.txt" in team["w"].prompts[-1][2]


def test_the_commit_the_cto_refused_is_not_judged_again_when_its_correction_is_cancelled(team):
    team["w"].script["plan.json"] = [{"tasks": [step("a")]}, {"tasks": [step("e")]}]
    team["w"].script["decision.json"] = [{"decision": "NO_GO", "note": "missing"}, {"decision": "GO", "note": "shopping"}]
    for _ in range(40):
        m = drive(team, 1)
        if "M1-e" in team["s"].load()["tasks"]:
            team["s"].update("M1-e", task="CANCELLED", attention=mission.GIVEN_UP)
            break
    m = drive(team)
    assert m["phase"] == "BLOCKED" and "refused this very commit" in m["why"]
