"""Project trust, policy and the decision a code change without verifiable criteria needs."""
import json
from pathlib import Path
import pytest
from dte import delivery, policy, quality
from test_controller import add, deliver, env, task  # noqa: F401 (fixture)
from test_core import git, make_repo
from test_s08_profiles import cli


def test_trust_is_per_project_explicit_and_never_the_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    make_repo(tmp_path / "repo"); cli(tmp_path, "init")
    out = cli(tmp_path, "start")
    assert out.returncode == 1 and "dte trust" in out.stderr
    assert cli(tmp_path, "trust", DTE_UNIT="w-T1").returncode == 1
    assert cli(tmp_path, "trust").returncode == 0 and "trusted" in cli(tmp_path, "policy").stdout
    assert cli(tmp_path, "trust", "--revoke").returncode == 0 and "not trusted" in cli(tmp_path, "policy").stdout
    with pytest.raises(ValueError, match="HOME"):
        policy.trust(tmp_path / "state", tmp_path)
    with pytest.raises(ValueError, match="HOME"):
        policy.trust(tmp_path / "state", tmp_path.parent)


def test_extra_paths_never_open_credentials_home_or_state(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "st"))
    (tmp_path / "s").mkdir()
    for bad in ("/", "~", "~/.ssh", "~/.claude/projects", "~/.config", "~/.codex", "~/.local", "~/st/dte", "~/.."):
        with pytest.raises(ValueError):
            policy.allow(tmp_path / "s", "read", bad)
    (tmp_path / "data").mkdir()
    policy.allow(tmp_path / "s", "write", "~/data")
    assert policy.load(tmp_path / "s")["write"] == [str(tmp_path / "data")]
    assert policy.load(tmp_path / "s")["check_network"] is False


def freeze(e, tid, contract):
    digest = delivery.freeze_criteria(e["p"].state / "criteria" / tid,
                                      "printf '<testsuite tests=\"1\"/>' > \"$DTE_REPORT\"", [], contract=contract)
    e["s"].add(tid, f"do {tid}", [], [f"{tid}*"], digest)


JUSTIFIED = {"objective": "o", "criteria": [{"id": "C1", "text": "t", "justification": "trust me"}]}


@pytest.mark.parametrize("contract", [None, JUSTIFIED,
                                      {"objective": "o", "criteria": [{"id": "P-syntax", "text": "t",
                                                                       "check": {"run": "true"}}]}])
def test_code_without_verifiable_criteria_waits_for_a_recorded_decision(env, contract):
    freeze(env, "T1", contract); env["ctl"].tick(); deliver(env, "T1", "T1.py"); env["ctl"].tick(); env["ctl"].tick()
    t = task(env, "T1")
    assert t["delivery"] == "VERIFIED" and t["review"] == "ACCEPTED" and "dte approve T1" in t["attention"]
    assert not (env["p"].repo / "T1.py").exists()
    env["s"].update("T1", approval={"sha": "0" * 40, "reason": "stale", "by": "operator"}); env["ctl"].tick()
    assert task(env, "T1")["delivery"] == "VERIFIED"
    env["s"].update("T1", approval={"sha": t["candidate"], "reason": "read it", "by": "operator"}); env["ctl"].tick()
    done = task(env, "T1")
    assert done["task"] == "DONE" and "read it" in " ".join(done["quality"]["gates"]["ACCEPTANCE"]["limits"])


def test_documentation_only_changes_need_no_decision(env):
    freeze(env, "T1", None); env["ctl"].tick(); deliver(env, "T1", "T1.md"); env["ctl"].tick()
    assert task(env, "T1")["task"] == "DONE"


def test_a_branch_changed_after_verification_is_never_integrated(env):
    env["w"].verdicts = []
    freeze(env, "T1", None); env["ctl"].tick(); deliver(env, "T1", "T1.md"); env["ctl"].tick()
    tree = env["p"].state / "worktrees/T1"
    (tree / "T1.md").write_text("changed afterwards"); git(tree, "commit", "-qam", "late")
    env["w"].verdicts = None; env["w"].die("PE")
    for _ in range(3):
        env["ctl"].tick()
    t = task(env, "T1")
    assert t["task"] == "RUNNING" and "changed after it was verified" in t["attention"]
    assert not (env["p"].repo / "T1.md").exists()


def test_records_are_never_written_through_a_link_left_by_a_worker(env):
    from dte import context
    env["ctl"].context_store()
    env["ctl"].tick()
    store = env["ctl"].context_store(); store.add("r1", "architecture", "t", "body", trust="authorized")
    env["s"].meta(records=store.index, project=env["p"].id)
    victim = env["p"].state.parent / "victim"; victim.write_text("untouched")
    records = env["s"].outbox("T1") / "records"; records.mkdir()
    (records / "r1.md").symlink_to(victim)
    env["ctl"].publish_records("T1")
    assert victim.read_text() == "untouched" and "body" in (records / "r1.md").read_text()


def test_the_private_git_is_not_read_while_the_worker_is_running(env):
    calls = []
    add(env, "T1"); env["ctl"].tick()
    ctl = env["make"]()
    ctl.isolated = lambda step, tid: calls.append(step)
    ctl.tick()
    assert calls == []
    env["w"].die("w-T1"); ctl.tick()
    assert "collect" in calls
