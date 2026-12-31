"""Token accounting and execution budgets. Providers, runtime and processes SIMULATED."""
import json
from dte import tokens
from dte.claude import Claude
from test_failover import launches, multi, start  # noqa: F401 (fixture)
from test_controller import add, deliver, env, task, workers  # noqa: F401 (fixture)


def used(e, provider, session, output):
    e["adapters"][provider].spent[session] = {"input_tokens": 10, "output_tokens": output}


def test_claude_usage_reports_cache_separately_and_unknown_is_not_zero(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    record = tmp_path / ".claude/projects/p/s1.jsonl"
    record.parent.mkdir(parents=True)
    claude = Claude()
    assert claude.usage("s1") is None
    record.write_text(json.dumps({"type": "user"}) + "\n")
    assert claude.usage("s1") is None                               # a record with no figures is not "0 tokens"
    entry = {"type": "assistant", "message": {"id": "m1", "model": "x", "usage": {
        "input_tokens": 3, "output_tokens": 7, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 900}}}
    record.write_text(json.dumps(entry) + "\n" + json.dumps(entry) + "\n")
    assert claude.usage("s1") == {"input_tokens": 3, "output_tokens": 7, "cache_write_tokens": 100,
                                  "cache_read_tokens": 900}


def test_accounting_by_task_agent_sprint_and_provider_marks_what_is_missing(multi):
    start(multi)
    t = task(multi, "T1")
    used(multi, "claude", t["session"], 50)
    multi["s"].update("T1", sprint="S7", executions=[*t["executions"], {"provider": "codex", "session": "c1"}])
    report = tokens.account(multi["s"].load(), multi["adapters"])
    assert report["tasks"]["T1"]["output_tokens"] == 50 and report["tasks"]["T1"]["status"] == "PARTIAL"
    assert report["providers"]["codex"]["status"] == "NOT_AVAILABLE"
    assert report["providers"]["codex"]["output_tokens"] is None          # never invented
    assert report["providers"]["claude"]["status"] == "PARTIAL"           # idle role panes left no record
    assert report["agents"]["WORKER"]["output_tokens"] == 50 and report["sprints"]["S7"]["output_tokens"] == 50


def test_review_sessions_are_accounted_to_the_task(env):
    add(env, "T1"); env["ctl"].tick(); deliver(env, "T1"); env["ctl"].tick()
    assert len(task(env, "T1")["review_sessions"]) == 1


def budgets(e, **limits):
    e["limits"].update(limits)


def limited(multi):
    multi["limits"] = {}
    make = multi["make"]
    def build():
        ctl = make()
        ctl.budgets = lambda: multi["limits"]
        return ctl
    multi["ctl"] = build()
    return multi


def test_task_token_budget_preserves_work_stops_and_reports(multi):
    e = limited(multi); t = start(e)
    budgets(e, task_output_tokens=100); used(e, "claude", t["session"], 150)
    e["ctl"].tick(); e["ctl"].tick()
    t = task(e, "T1")
    assert t["held"] and "budget" in t["attention"] and "150/100" in t["attention"] and workers(e) == []
    assert t["task"] == "RUNNING" and t["delivery"] == "NONE" and t["snapshot"].endswith("T1-h1")
    assert (e["p"].state / "worktrees/T1/T1-half.txt").exists()


def test_a_raised_budget_lets_the_task_resume(multi):
    e = limited(multi); t = start(e)
    budgets(e, execution_output_tokens=100); used(e, "claude", t["session"], 150); e["ctl"].tick()
    budgets(e, execution_output_tokens=1000)
    e["s"].update("T1", held=False, parked=True, held_reason=""); e["ctl"].tick()
    assert workers(e) == ["w-T1"] and task(e, "T1")["crashes"] == 0


def test_completed_delivery_over_budget_still_goes_through_every_gate(multi):
    e = limited(multi); t = start(e)
    (e["p"].state / "worktrees/T1/T1-half.txt").unlink()
    budgets(e, task_output_tokens=1); used(e, "claude", t["session"], 150)
    deliver(e, "T1"); e["ctl"].tick()
    assert task(e, "T1")["task"] == "DONE" and task(e, "T1")["evidence_refs"]


def test_sprint_budget_stops_admission(multi):
    e = limited(multi); t = start(e)
    e["s"].update("T1", sprint="S7")
    add(e, "T2"); e["s"].update("T2", sprint="S7")
    budgets(e, sprint_output_tokens=100); used(e, "claude", t["session"], 150); e["ctl"].tick()
    assert task(e, "T2")["task"] == "PENDING" and "sprint budget" in task(e, "T2")["attention"]


def test_provider_budget_exhausted_while_running_fails_over_without_marking_it_down(multi):
    e = limited(multi); t = start(e)
    e["config"]["claude"]["budget_output_tokens"] = 100; used(e, "claude", t["session"], 150); e["ctl"].tick()
    t = task(e, "T1")
    assert t["provider"] == "kilo" and t["failure"] == "BUDGET" and e["s"].load().get("down", {}) == {}
    assert t["snapshot"].endswith("T1-f1") and workers(e) == ["w-T1"]


def test_token_budget_is_not_assumed_met_when_the_provider_does_not_measure(multi):
    e = limited(multi); e["config"]["claude"]["authorized"] = False
    budgets(e, task_output_tokens=100); add(e, "T1"); e["ctl"].tick()
    assert task(e, "T1")["task"] == "PENDING" and "not measurable" in task(e, "T1")["attention"]


def test_time_budget_works_for_any_provider(multi):
    e = limited(multi); e["config"]["claude"]["authorized"] = False
    budgets(e, task_minutes=10); start(e)
    e["now"][0] += 601; e["ctl"].tick()
    assert task(e, "T1")["held"] and "minutes" in task(e, "T1")["attention"] and workers(e) == []


def test_recovery_attempts_are_configurable(multi):
    e = limited(multi); start(e); budgets(e, max_crashes=0)
    e["w"].die("w-T1"); e["ctl"].tick()
    assert len(launches(e)) == 1 and "kept dying" in task(e, "T1")["attention"]


def test_provider_budget_with_no_fallback_stops_the_worker(multi):
    e = limited(multi); t = start(e)
    for name in ("codex", "kilo"):
        e["config"][name]["authorized"] = False
    e["config"]["claude"]["budget_output_tokens"] = 100; used(e, "claude", t["session"], 150)
    e["ctl"].tick(); e["ctl"].tick()
    assert task(e, "T1")["held"] and "provider budget" in task(e, "T1")["attention"] and workers(e) == []
    e["s"].update("T1", held=False, parked=True, held_reason=""); e["ctl"].tick()
    assert len(launches(e)) == 1                       # resuming does not launch on an exhausted provider
