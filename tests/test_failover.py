"""Routing, failure handling and failover in the controller. Real git; runtime, processes and providers SIMULATED."""
import pytest
from dte import failure, procs
from dte.controller import MAX_FAILOVERS, MAX_WAITS
from dte.providers import Adapter
from dte.scheduler import working
from test_controller import World, add, deliver, env, task, workers  # noqa: F401 (fixture)
from test_core import git


class Fake(Adapter):
    capabilities = frozenset({"worker", "interactive"})

    def __init__(self, name, resume=False, used=0):
        super().__init__("m")
        self.name, self.signals, self.sessions, self.resumes, self.used = name, {}, set(), resume, used
        self.spent = {}
        if resume:
            self.capabilities = self.capabilities | {"resume", "review", "usage"}

    def discover(self): return "/bin/true"
    def worker(self, session, prompt, resume, writable=(), model=None): return [self.name, "resume" if resume else "new", session, prompt]
    def role(self, session, role, resume): return [self.name, "role", session]
    def reviewer(self, session, prompt): return [self.name, "review", session, prompt]
    def has_session(self, session): return self.resumes and session in self.sessions
    def failure(self, session, since): return self.signals.get(session)
    def usage(self, session):
        if session in self.spent:
            return self.spent[session]
        return {"output_tokens": self.used} if self.resumes and self.used else None


@pytest.fixture
def multi(env):
    adapters = {"claude": Fake("claude", resume=True), "codex": Fake("codex"), "kilo": Fake("kilo")}
    config = {"claude": {"authorized": True, "priority": 0}, "codex": {"authorized": True, "priority": 1},
              "kilo": {"authorized": True, "priority": 2, "fallback_rank": 1}}
    env["a"] = adapters["claude"]
    env.update(adapters=adapters, config=config)
    env["make"] = lambda f=env["make"]: _with(f, adapters, config)
    env["ctl"] = env["make"]()
    return env


def _with(make, adapters, config):
    ctl = make()
    ctl.agent, ctl.adapters, ctl.registry = adapters["claude"], adapters, lambda: config
    return ctl


def fail(e, tid, kind, die=False):
    t = task(e, tid)
    e["adapters"][t["provider"]].signals[t["session"]] = kind
    if die:
        e["w"].die(f"w-{tid}")


def start(e, tid="T1"):
    add(e, tid); e["ctl"].tick()
    tree = e["p"].state / "worktrees" / tid
    (tree / f"{tid}-half.txt").write_text("unfinished")
    return task(e, tid)


def launches(e, tid="T1"): return [a for n, a in e["w"].launched if n == f"w-{tid}"]


def test_routing_follows_priority_and_records_who_ran(multi):
    t = start(multi)
    assert t["provider"] == "claude" and launches(multi)[0][0] == "claude"
    assert t["executions"] == [{"provider": "claude", "session": t["session"]}]


def test_a_task_waits_with_reasons_when_no_provider_can_run_it(multi):
    for c in multi["config"].values(): c["authorized"] = False
    add(multi, "T1"); multi["ctl"].tick()
    assert workers(multi) == [] and task(multi, "T1")["task"] == "PENDING"
    assert "no eligible provider" in task(multi, "T1")["attention"] and "not authorized" in task(multi, "T1")["attention"]


def test_required_capabilities_drive_the_choice(multi):
    multi["config"]["claude"]["authorized"] = False
    add(multi, "T1"); multi["s"].update("T1", needs=["resume"])
    multi["ctl"].tick()
    assert workers(multi) == [] and "lacks resume" in task(multi, "T1")["attention"]


@pytest.mark.parametrize("kind", [failure.QUOTA_EXHAUSTED, failure.AUTH_REQUIRED])
def test_blocking_failure_moves_the_task_and_keeps_everything(multi, kind):
    before = start(multi)
    fail(multi, "T1", kind)
    multi["ctl"].tick()
    after = task(multi, "T1")
    assert after["provider"] == "kilo" and after["session"] != before["session"]       # preferred fallback
    assert launches(multi)[-1][:2] == ["kilo", "new"] and workers(multi) == ["w-T1"]
    for key in ("branch", "worktree", "base", "digest", "prompt", "scope", "crashes"):
        assert after[key] == before[key]
    assert (multi["p"].state / "worktrees/T1/T1-half.txt").read_text() == "unfinished"
    assert git(multi["p"].repo, "show", f"{after['snapshot']}:T1-half.txt") == "unfinished"
    assert any("failover" in (multi["p"].state / r).read_text() for r in after["evidence_refs"])
    assert multi["s"].load()["down"]["claude"]["class"] == kind and multi["s"].load()["down"]["claude"]["until"] is None
    assert len(multi["w"].snapshot().agents(multi["p"].id, "w-T1", after["session"])) == 1
    multi["ctl"].tick(); multi["make"]().tick()
    assert len(launches(multi)) == 2                                                   # no duplicates


def test_new_tasks_avoid_a_provider_that_is_down(multi):
    start(multi); fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick()
    add(multi, "T2"); multi["ctl"].tick()
    assert task(multi, "T2")["provider"] == "codex"                                    # priority, not fallback


def test_old_process_must_be_dead_before_a_substitute_exists(multi):
    before = start(multi)
    multi["w"].stubborn.add("w-T1"); fail(multi, "T1", failure.QUOTA_EXHAUSTED)
    multi["ctl"].tick(); multi["ctl"].tick()
    assert len(launches(multi)) == 1 and task(multi, "T1")["session"] == before["session"]
    assert "will not die" in task(multi, "T1")["attention"]


def test_no_substitute_beside_an_unknown_process(multi):
    start(multi)
    tree = str(multi["p"].state / "worktrees/T1")
    multi["w"].unknown.append(procs.Proc(9999, 1, 1, ["vim"], tree, "", ""))
    fail(multi, "T1", failure.QUOTA_EXHAUSTED, die=True)
    multi["ctl"].tick()
    assert len(launches(multi)) == 1 and "unknown process" in task(multi, "T1")["attention"]


def test_with_nowhere_to_go_the_running_worker_is_left_alone(multi):
    multi["config"]["codex"]["authorized"] = multi["config"]["kilo"]["authorized"] = False
    start(multi); fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick()
    assert workers(multi) == ["w-T1"] and "w-T1" in multi["w"].live
    assert "no provider" in task(multi, "T1")["attention"]


def test_failovers_are_limited(multi):
    start(multi)
    for _ in range(MAX_FAILOVERS):
        fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick()
    last = task(multi, "T1")
    fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick()
    assert task(multi, "T1")["session"] == last["session"] and len(launches(multi)) == 1 + MAX_FAILOVERS


@pytest.mark.parametrize("kind", [failure.UNKNOWN, failure.RATE_LIMITED, failure.NETWORK_ERROR,
                                  failure.PROVIDER_UNAVAILABLE])
def test_a_live_worker_is_never_touched_for_these(multi, kind):
    before = start(multi); fail(multi, "T1", kind)
    multi["ctl"].tick(); multi["ctl"].tick()
    after = task(multi, "T1")
    assert len(launches(multi)) == 1 and "w-T1" in multi["w"].live and after["session"] == before["session"]
    assert kind in after["attention"] and "claude" not in multi["s"].load().get("down", {})


def test_unavailable_provider_is_left_only_after_a_stall(multi):
    start(multi); fail(multi, "T1", failure.PROVIDER_UNAVAILABLE); multi["ctl"].tick()
    multi["now"][0] += 120; multi["ctl"].tick()
    assert task(multi, "T1")["provider"] == "kilo"


@pytest.mark.parametrize("kind", [failure.RATE_LIMITED, failure.NETWORK_ERROR])
def test_dead_worker_after_a_throttle_waits_and_resumes_the_same_provider(multi, kind):
    before = start(multi); multi["a"].sessions.add(before["session"])
    fail(multi, "T1", kind, die=True)
    multi["ctl"].tick(); multi["ctl"].tick()
    assert len(launches(multi)) == 1 and kind in task(multi, "T1")["attention"]
    multi["now"][0] += 301; multi["ctl"].tick()
    after = task(multi, "T1")
    assert launches(multi)[-1][:3] == ["claude", "resume", before["session"]]
    assert after["crashes"] == 0 and after["waits"] == 1


def test_waiting_is_limited(multi):
    start(multi)
    for _ in range(MAX_WAITS + 2):
        fail(multi, "T1", failure.RATE_LIMITED, die=True)
        multi["ctl"].tick(); multi["now"][0] += 301; multi["ctl"].tick()
    assert len(launches(multi)) == 1 + MAX_WAITS and "w-T1" not in multi["w"].live


def test_crash_without_a_signal_resumes_and_does_not_switch_provider(multi):
    before = start(multi); multi["a"].sessions.add(before["session"])
    multi["w"].die("w-T1"); multi["ctl"].tick()
    assert launches(multi)[-1][:3] == ["claude", "resume", before["session"]]
    assert task(multi, "T1")["crashes"] == 1 and task(multi, "T1")["failure"] == failure.PROCESS_CRASHED


def test_failed_replacement_launch_leaves_one_writer_and_stays_bounded(multi):
    start(multi)
    real = multi["w"].open
    def broken(name, *a):
        if name == "w-T1": raise RuntimeError("did not start")
        real(name, *a)
    multi["w"].open = broken
    fail(multi, "T1", failure.QUOTA_EXHAUSTED)
    for _ in range(8): multi["ctl"].tick()
    t = task(multi, "T1")
    assert t["provider"] == "kilo" and t["crashes"] == 2 and "w-T1" not in multi["w"].live
    assert (multi["p"].state / "worktrees/T1/T1-half.txt").exists()


def test_no_failover_without_memory(multi):
    before = start(multi); multi["free"][0] = 1000
    fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick()
    assert task(multi, "T1")["session"] == before["session"] and "w-T1" in multi["w"].live
    assert "memory low" in task(multi, "T1")["attention"]


def test_reset_lets_a_blocked_task_continue(multi):
    multi["config"]["codex"]["authorized"] = multi["config"]["kilo"]["authorized"] = False
    start(multi); fail(multi, "T1", failure.AUTH_REQUIRED, die=True); multi["ctl"].tick()
    assert len(launches(multi)) == 1
    multi["ctl"].reset_provider("claude"); multi["ctl"].tick()
    assert len(launches(multi)) == 2 and task(multi, "T1")["crashes"] == 0


def test_interrupt_preserves_work_and_resume_is_not_a_crash(multi):
    before = start(multi)
    multi["s"].update("T1", held=True); multi["ctl"].tick(); multi["ctl"].tick()
    held = task(multi, "T1")
    assert "w-T1" not in multi["w"].live and held["task"] == "RUNNING" and "interrupted" in held["attention"]
    assert git(multi["p"].repo, "show", f"{held['snapshot']}:T1-half.txt") == "unfinished"
    assert working(multi["s"].load()["tasks"]) == []
    multi["s"].update("T1", held=False, parked=True); multi["ctl"].tick()
    assert workers(multi) == ["w-T1"] and task(multi, "T1")["crashes"] == 0
    assert task(multi, "T1")["session"] == before["session"]


def test_reviewer_needs_memory_and_is_never_substituted(multi):
    start(multi); multi["ctl"].tick()
    deliver(multi, "T1"); multi["free"][0] = 1000
    multi["ctl"].tick()
    assert multi["w"].asked == [] and "review not started" in task(multi, "T1")["attention"]
    multi["free"][0] = 32000; multi["ctl"].tick()
    assert [a[:2] for n, a in multi["w"].launched if n == "PE"][-2][0] == "claude" and task(multi, "T1")["task"] == "DONE"
    assert multi["s"].load()["history"]["claude"]["integrated"] == 1


def test_correction_round_waits_for_memory_without_counting_a_crash(multi):
    start(multi)
    multi["w"].verdicts = ["CHANGES_REQUESTED"]
    deliver(multi, "T1")
    real = multi["ctl"].memory
    multi["ctl"].memory = lambda: (1000, 0.0) if task(multi, "T1").get("rounds") else real()
    multi["ctl"].tick()
    assert len(launches(multi)) == 1 and "not restarted" in task(multi, "T1")["attention"]
    multi["ctl"].memory = real; multi["ctl"].tick()
    assert len(launches(multi)) == 2 and task(multi, "T1")["crashes"] == 0


def test_replace_is_refused_before_stopping_when_memory_is_short(multi):
    before = start(multi); multi["free"][0] = 1000
    multi["s"].update("T1", replace=True); multi["ctl"].tick()
    assert "w-T1" in multi["w"].live and task(multi, "T1")["session"] == before["session"]


def test_budget_uses_only_measured_tokens(multi):
    multi["a"].used = 500
    multi["config"]["claude"]["budget_output_tokens"] = 400
    start(multi, "T1"); add(multi, "T2"); multi["ctl"].tick()
    # since S07 the running task leaves the exhausted provider too (to the fallback rank), new ones skip it
    assert task(multi, "T1")["provider"] == "kilo" and task(multi, "T2")["provider"] == "codex"


def test_unverified_input_and_blocked_task_only_raise_attention(multi):
    start(multi)
    multi["now"][0] += 120; multi["ctl"].tick()
    assert task(multi, "T1")["failure"] == failure.INPUT_UNVERIFIED and len(launches(multi)) == 1
    multi["w"].visual["w-T1"] = "blocked"; multi["ctl"].tick()
    assert task(multi, "T1")["failure"] == failure.TASK_BLOCKED and "w-T1" in multi["w"].live


def test_reset_is_effective_while_the_worker_still_shows_the_old_error(multi):
    multi["config"]["codex"]["authorized"] = multi["config"]["kilo"]["authorized"] = False
    start(multi)
    t = task(multi, "T1")
    multi["a"].signals[t["session"]] = failure.QUOTA_EXHAUSTED
    multi["a"].failure = lambda session, since: multi["a"].signals.get(session) if since <= 1000.0 else None
    multi["ctl"].tick()
    multi["now"][0] += 10; multi["ctl"].reset_provider("claude"); multi["ctl"].tick()
    assert multi["s"].load()["down"] == {} and len(launches(multi)) == 1


def test_no_review_is_launched_while_the_reviewer_provider_is_down(multi):
    start(multi)
    multi["ctl"].mark_down("claude", failure.QUOTA_EXHAUSTED)
    deliver(multi, "T1"); multi["ctl"].tick()
    assert multi["w"].asked == [] and task(multi, "T1")["review"] == "BLOCKED"
    multi["ctl"].reset_provider("claude"); multi["ctl"].tick()
    assert task(multi, "T1")["task"] == "DONE"


# ---- S06-R1: review availability
def pe_launches(e): return [a for n, a in e["w"].launched if n == "PE" and a[1] == "review"]


def test_delivery_is_preserved_and_review_blocked_while_the_reviewer_provider_is_down(multi):
    start(multi)
    multi["ctl"].mark_down("claude", failure.QUOTA_EXHAUSTED)
    deliver(multi, "T1"); multi["ctl"].tick(); multi["ctl"].tick()
    t = task(multi, "T1")
    assert t["review"] == "BLOCKED" and t["delivery"] == "VERIFIED" and t["task"] == "RUNNING"
    assert git(multi["p"].repo, "rev-parse", "refs/dte/candidates/T1") == t["candidate"]
    assert pe_launches(multi) == [] and not (multi["p"].repo / "T1.txt").exists()     # nothing approved or merged
    multi["ctl"].reset_provider("claude"); multi["ctl"].tick(); multi["ctl"].tick()
    assert len(pe_launches(multi)) == 1 and task(multi, "T1")["task"] == "DONE"


def test_reviewer_hitting_its_quota_blocks_the_review_without_spending_attempts(multi):
    start(multi); multi["w"].verdicts = [None]
    deliver(multi, "T1"); multi["ctl"].tick()
    session = multi["s"].load()["roles"]["PE"]
    multi["a"].signals[session] = failure.QUOTA_EXHAUSTED
    multi["ctl"].tick(); multi["ctl"].tick()
    t = task(multi, "T1")
    assert t["review"] == "BLOCKED" and t["review_attempts"] == 0 and multi["s"].load()["reviewing"] is None
    assert multi["s"].load()["down"]["claude"]["class"] == failure.QUOTA_EXHAUSTED
    multi["w"].verdicts = None
    multi["ctl"].reset_provider("claude"); multi["ctl"].tick(); multi["ctl"].tick()
    assert task(multi, "T1")["task"] == "DONE"


def test_a_review_blocked_by_a_verdict_stays_blocked_after_reset(multi):
    start(multi); multi["w"].verdicts = ["BLOCKED"]
    deliver(multi, "T1"); multi["ctl"].tick()
    multi["ctl"].reset_provider("claude"); multi["ctl"].tick()
    assert task(multi, "T1")["review"] == "BLOCKED" and len(pe_launches(multi)) == 1


# ---- S06-R1: operator-driven provider switch
def test_resuming_an_interrupted_task_whose_provider_was_disabled_moves_it(multi):
    before = start(multi)
    multi["s"].update("T1", held=True); multi["ctl"].tick()
    multi["config"]["claude"]["authorized"] = False
    multi["s"].update("T1", held=False, parked=True); multi["ctl"].tick()
    after = task(multi, "T1")
    assert after["provider"] == "kilo" and after["session"] != before["session"] and after["crashes"] == 0
    assert after["branch"] == before["branch"] and after["digest"] == before["digest"]
    assert git(multi["p"].repo, "show", f"{after['snapshot']}:T1-half.txt") == "unfinished"
    assert "claude" not in multi["s"].load().get("down", {}) and not multi["s"].load().get("history", {}).get("claude")


def test_a_crash_on_a_disabled_provider_still_waits_for_a_person(multi):
    start(multi); multi["config"]["claude"]["authorized"] = False
    multi["w"].die("w-T1"); multi["ctl"].tick()
    assert len(launches(multi)) == 1 and "no longer authorized" in task(multi, "T1")["attention"]


def test_review_request_carries_the_frozen_files_so_the_reviewer_reads_nothing_outside_its_directory(multi):
    gate = multi["p"].repo.parent / "gate.sh"
    gate.write_text("echo GATE-CONTENT\n")
    add(multi, "T1")
    criteria = multi["p"].state / "criteria" / "T1"
    (criteria / "gate.sh").write_text(gate.read_text())
    (criteria / "big.bin").write_text("x" * 100_000)
    text = multi["ctl"].frozen("T1")
    assert "GATE-CONTENT" in text and str(criteria) not in text and len(text) < 20_000 and "truncated" in text
    assert "gate.sh" in text and "criteria.json" not in text


def test_the_worker_is_told_its_outbox(multi):
    seen = {}
    multi["a"].worker = lambda session, prompt, resume, writable=(): seen.update(w=writable) or ["claude", session, prompt]
    start(multi)
    assert [str(p) for p in seen["w"]] == [str(multi["s"].outbox("T1"))]
