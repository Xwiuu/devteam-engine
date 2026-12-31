"""Waste that was demonstrated in the S06 code: repeated acceptance, rewrites, re-reads, resent context."""
import json, os
from dte import delivery
from dte.claude import Claude
from test_controller import add, deliver, env, task, workers  # noqa: F401 (fixture)
from test_core import git


def counting(env):
    log = env["p"].state.parent / "runs.log"
    add(env, "T1", command=f"echo run >> {log}; printf '<testsuite tests=\"1\"/>' > \"$DTE_REPORT\"")
    return lambda: len(log.read_text().splitlines()) if log.exists() else 0


def test_the_same_commit_is_accepted_only_once(env):
    runs = counting(env)
    env["ctl"].tick(); deliver(env, "T1"); env["ctl"].tick()
    assert task(env, "T1")["task"] == "DONE" and runs() == 1          # verify and land saw the same commit
    assert task(env, "T1")["evidence"]["tests"] == 1


def test_a_blocked_merge_does_not_rerun_acceptance_every_pass(env, monkeypatch):
    runs = counting(env)
    env["ctl"].tick(); deliver(env, "T1")
    def blocked(repo, candidate):
        raise delivery.Blocked("operator checkout is dirty")
    monkeypatch.setattr(delivery, "merge", blocked)
    for _ in range(4):
        env["ctl"].tick()
    assert runs() == 1 and "dirty" in task(env, "T1")["attention"]


def test_changed_criteria_commit_or_environment_invalidate_the_result(env, monkeypatch):
    log = env["p"].state.parent / "runs.log"
    passes = f"echo run >> {log}; printf '<testsuite tests=\"1\"/>' > \"$DTE_REPORT\""
    cache = {}
    def accept(sha, command=passes, path=None):
        criteria = env["p"].state / "c" / str(abs(hash(command)))
        if not criteria.exists():
            delivery.freeze_criteria(criteria, command, [])
        if path:
            monkeypatch.setenv("PATH", path)
        delivery.accept(env["p"].repo, criteria, sha, lambda a, rw: a, 60, None, cache)
        return len(log.read_text().splitlines())
    assert accept("a" * 40) == 1 and accept("a" * 40) == 1
    assert accept("b" * 40) == 2
    assert accept("b" * 40, passes + " # other criteria") == 3
    assert accept("b" * 40, path=os.environ["PATH"] + ":/opt/other") == 4


def test_a_failure_is_never_cached(env):
    log = env["p"].state.parent / "runs.log"
    criteria = env["p"].state / "c"
    delivery.freeze_criteria(criteria, f"echo run >> {log}; exit 1", [])
    cache = {}
    for _ in range(2):
        try:
            delivery.accept(env["p"].repo, criteria, "a" * 40, lambda a, rw: a, 60, None, cache)
        except delivery.Refused:
            pass
    assert len(log.read_text().splitlines()) == 2 and cache == {}


def test_an_idle_pass_writes_nothing(env):
    add(env, "T1"); env["ctl"].tick(); env["ctl"].tick()
    ledger = env["p"].state / "state.json"
    before = ledger.stat().st_ino
    for _ in range(3):
        env["ctl"].tick()
    assert ledger.stat().st_ino == before and workers(env) == ["w-T1"]


def test_panes_are_listed_once_per_pass(env):
    for t in ("T1", "T2", "T3"):
        add(env, t)
    env["ctl"].tick(); env["ctl"].tick()
    calls, real = [], env["w"].panes
    env["w"].panes = lambda: calls.append(1) or real()
    env["ctl"].tick()
    assert len(calls) == 1


def test_an_unchanged_transcript_is_not_read_again(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    record = tmp_path / ".claude/projects/p/s1.jsonl"
    record.parent.mkdir(parents=True)
    line = json.dumps({"type": "assistant", "message": {"id": "m1", "model": "x", "usage": {"output_tokens": 7}}})
    record.write_text(line + "\n")
    reads, real = [], type(record).read_text
    monkeypatch.setattr(type(record), "read_text", lambda self, *a, **k: reads.append(self) or real(self, *a, **k))
    claude = Claude()
    for _ in range(3):
        assert claude.usage("s1")["output_tokens"] == 7
        claude.failure("s1", 0); claude.loaded_skills("s1")
    assert len(reads) == 1
    record.write_text(line + "\n" + line.replace("m1", "m2") + "\n")
    assert claude.usage("s1")["output_tokens"] == 14 and len(reads) == 2


def test_resumed_session_is_not_sent_the_optional_context_again(env):
    add(env, "T1"); env["ctl"].tick()
    first = env["w"].launched[-1][1][-1]
    env["a"].sessions.add(task(env, "T1")["session"])
    env["w"].die("w-T1"); env["ctl"].tick()
    again = env["w"].launched[-1][1]
    assert again[1] == "--resume"
    for kept in ("Rules that always apply", "## Acceptance", "## Scope", "## Working agreement"):
        assert kept in again[-1]
    assert "## Skills for this role" in first and "## Skills for this role" not in again[-1]
    assert len(again[-1]) < len(first) + 600                        # only the new checkpoint may add to it
