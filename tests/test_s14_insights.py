"""Engineering intelligence: every figure from a small synthetic ledger whose answers are known by hand."""
import hashlib, json
import pytest
from dte import insights, tokens
from test_core import make_repo
from test_controller import add, deliver, env, task  # noqa: F401 (fixture)
from test_s07_cli import cli


class Usage:
    capabilities = frozenset({"usage"})
    def __init__(self, known): self.known = known
    def usage(self, sid):
        return dict(zip(tokens.KEYS, (1, self.known[sid], 0, 100))) if sid in self.known else None


class Mute:
    capabilities = frozenset({"worker"})


def ledger(state, tasks, log, **more):
    state.mkdir(parents=True, exist_ok=True)
    (state / "state.json").write_text(json.dumps({"tasks": tasks, **more}))
    (state / "events.jsonl").write_text("".join(json.dumps(dict(zip(("ts", "task", "event", "detail"), e))) + "\n"
                                                for e in log))


def evidence(state, tid, n, kind, data):
    path = state / "evidence" / tid / f"{n:03}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"kind": kind, "data": data}))
    return str(path.relative_to(state))


def done(tid, start, end, providers=("claude",), **more):
    return {"task": "DONE", "delivery": "INTEGRATED", "review": "ACCEPTED", "crashes": 0, "refusals": 0, "verdicts": 1,
            "first_started": start, "done_at": end, "review_s": 10, "integration_s": 1, "provider": providers[-1],
            "executions": [{"provider": p, "session": f"{tid}-{p}"} for p in providers],
            "review_sessions": [f"{tid}-pe"], **more}


def clean(tid, start=0, end=0):
    return [(start, tid, "task", "RUNNING"), (start, tid, "started", {}), (end, tid, "review", "ACCEPTED"),
            (end, tid, "delivery", "INTEGRATED"), (end, tid, "task", "DONE")]


def sent_back(tid, *between):
    """The log of a task started once more after each thing in `between`."""
    first, *rest = clean(tid)
    return [first, *[e for b in between for e in ((0, tid, "started", {}), (0, tid, *b))], *rest]


def test_quality_time_and_rework_of_one_provider(tmp_path):
    defect = lambda severity: {"severity": severity, "criterion": "C1"}
    refs = [evidence(tmp_path, "T2", 1, "quality", {"gates": {"ACCEPTANCE": {"state": "FAIL", "defects": [defect("major")]},
                                                               "QA": {"state": "FAIL", "defects": []},
                                                               "REVIEW": {"state": "NOT_RUN", "defects": []}}}),
            evidence(tmp_path, "T2", 2, "review", {"decision": "CHANGES_REQUESTED", "defects": [defect("minor"), defect("blocker")]}),
            evidence(tmp_path, "T2", 3, "review", {"decision": "ACCEPTED"})]
    # the counter says one refusal (the final one is never counted) and `rounds` was reset by a replacement
    ledger(tmp_path, {"T1": done("T1", 0, 100), "T2": done("T2", 50, 250, refusals=1, crashes=1, rounds=0, verdicts=2, evidence_refs=refs),
                      "T3": done("T3", 300, 330)},
           clean("T1") + sent_back("T2", ("refused", "x"), ("refused", "y"), ("review", "CHANGES_REQUESTED")) + clean("T3"))
    r = insights.collect(tmp_path, {})
    total = r["project"]
    assert r["providers"] == {"claude": total}
    assert (total["tasks"], total["integrated"]) == (3, 3)
    assert total["first_pass"] == {"k": 2, "n": 3, "small_sample": True}
    assert total["defects"] == {"blocker": 1, "major": 1, "minor": 1}
    assert total["gate_failures"] == {"ACCEPTANCE": 1, "QA": 1}
    assert total["duration_s"] == {"median": 100, "min": 30, "max": 200, "n": 3, "small_sample": True}
    assert total["review_share"]["value"] == pytest.approx(30 / 330, abs=.001)
    assert total["integration_share"]["value"] == pytest.approx(3 / 330, abs=.001)
    assert total["rework"] == {"refusals": 2, "change_requests": 1, "rejections": 0, "crashes": 1, "failovers": 0,
                               "extra_executions": 3}
    # open during 0-250 and 300-330: the idle gap is not wall time
    assert r["parallelism"] == {"value": round(330 / 280, 2), "task_s": 330, "wall_s": 280, "n": 3, "small_sample": True}
    assert r["incomplete_log"] == [] and r["unreadable_evidence"] == 0


def test_tokens_keep_their_kinds_and_status_and_are_never_estimated(tmp_path):
    tasks = {"T1": done("T1", 0, 10), "T2": done("T2", 0, 10),
             "T3": done("T3", 0, 0, task="RUNNING", delivery="NONE", review="", done_at=None, review_sessions=[])}
    ledger(tmp_path, tasks, clean("T1") + clean("T2"), roles={"PE": "idle"})
    known = {"T1-claude": 10, "T2-claude": 30, "T3-claude": 100, "T1-pe": 7}
    r = insights.collect(tmp_path, {"claude": Usage(known)})
    worker, review = r["project"]["tokens"]["worker"], r["project"]["tokens"]["review"]
    assert worker["total"] == {"input_tokens": 3, "output_tokens": 140, "cache_write_tokens": 0,
                               "cache_read_tokens": 300, "status": "REPORTED"}
    assert worker["per_integrated"]["output_tokens"] == 20 and worker["per_integrated"]["n"] == 2     # T3 is not in it
    assert review["total"]["status"] == "PARTIAL" and review["total"]["output_tokens"] == 7
    assert review["per_integrated"] is None                            # half of the sessions is not a mean
    assert r["sessions"]["claude"]["status"] == "PARTIAL" and r["sessions"]["claude"]["output_tokens"] == 147


def test_failover_has_its_own_row_and_nothing_is_counted_twice(tmp_path):
    ledger(tmp_path, {"T1": done("T1", 0, 10), "T2": done("T2", 0, 20, ("codex",)),
                      "T3": done("T3", 0, 30, ("codex", "claude"), failovers=1),
                      "T4": {"task": "PENDING", "delivery": "NONE"}}, clean("T1") + clean("T2") + clean("T3"))
    r = insights.collect(tmp_path, {"claude": Usage({"T1-claude": 5, "T3-claude": 6}), "codex": Mute()})
    rows = r["providers"]
    assert set(rows) == {"claude", "codex", "codex > claude"}
    assert [rows[n]["tasks"] for n in rows] == [1, 1, 1] and rows["codex > claude"]["rework"]["failovers"] == 1
    assert sum(g["integrated"] for g in rows.values()) == r["project"]["integrated"] == 3
    assert r["project"]["tasks"] == 4 and r["not_started"] == 1
    assert rows["codex"]["tokens"]["worker"]["total"]["status"] == "NOT_AVAILABLE"
    assert rows["codex"]["tokens"]["worker"]["total"]["output_tokens"] is None
    assert rows["codex > claude"]["tokens"]["worker"]["total"]["status"] == "PARTIAL"


def test_missing_values_are_not_zero(tmp_path):
    old = {"task": "DONE", "delivery": "INTEGRATED", "provider": "claude"}
    ledger(tmp_path, {"T1": old, "T2": done("T2", 0, 10, review_s=None)}, clean("T1") + clean("T2"))
    total = insights.collect(tmp_path, {})["project"]
    assert total["duration_s"]["n"] == 1 and total["review_share"] is None
    assert total["integration_share"] == {"value": .1, "n": 1, "small_sample": True}
    ledger(tmp_path, {"T1": old}, [])
    alone = insights.collect(tmp_path, {})
    assert alone["project"]["duration_s"] is None and alone["parallelism"] is None
    assert alone["project"]["rework"]["crashes"] is None and alone["project"]["rework"]["extra_executions"] is None
    assert alone["project"]["defects"] is None and alone["project"]["gate_failures"] is None
    assert alone["project"]["rework"]["refusals"] is None
    assert any(line.split() == ["defects", "blocker/major/minor", "-", "-"] for line in insights.render(alone).splitlines())
    assert alone["project"]["first_pass"] is None                      # no log and no verdict counter: unknown
    assert alone["project"]["tokens"]["worker"] is None
    assert alone["api_usage"] is None and alone["mission"] is None


def test_the_sample_mark_ends_at_five(tmp_path):
    for n, small in ((4, True), (5, False)):
        names = [f"T{i}" for i in range(n)]
        ledger(tmp_path, {t: done(t, 0, 10) for t in names}, [e for t in names for e in clean(t)])
        r = insights.collect(tmp_path, {})
        assert r["project"]["first_pass"] == {"k": n, "n": n, "small_sample": small}
        assert (f"{n}/{n} *" in insights.render(r)) is small
        assert "small sample: not a comparison" in insights.render(r)


def test_refused_tasks_that_never_integrated_count_against_first_pass(tmp_path):
    stuck = done("T1", 0, None, task="RUNNING", delivery="REFUSED", review="", verdicts=0)
    ledger(tmp_path, {"T1": stuck}, [(0, "T1", "task", "RUNNING"), (0, "T1", "started", {}), (0, "T1", "refused", "x"),
                                     (0, "T1", "delivery", "REFUSED")])
    total = insights.collect(tmp_path, {})["project"]
    assert total["first_pass"] == {"k": 0, "n": 1, "small_sample": True} and total["integrated"] == 0


def test_a_torn_or_lost_log_is_reported_and_does_not_break(tmp_path):
    ledger(tmp_path, {"T1": done("T1", 0, 10), "T2": done("T2", 0, 10, verdicts=3, rounds=2)}, clean("T1"))
    with open(tmp_path / "events.jsonl", "ab") as f:
        f.write(b'{"ts": 1, "task": "T2", "event": "sta\xff')
    empty = tmp_path / "evidence/T2/001.json"
    empty.parent.mkdir(parents=True); empty.touch()                    # what a power cut leaves
    state = json.loads((tmp_path / "state.json").read_text())
    state["tasks"]["T2"]["evidence_refs"] = ["evidence/T2/001.json", "evidence/T2/002.json"]
    (tmp_path / "state.json").write_text(json.dumps(state))
    r = insights.collect(tmp_path, {})
    assert (r["unreadable_events"], r["incomplete_log"], r["unreadable_evidence"]) == (1, ["T2"], 2)
    assert r["project"]["rework"]["change_requests"] == 2 and r["project"]["first_pass"]["k"] == 1
    text = insights.render(r)
    assert "T2" in text and "lower bounds" in text


def test_counters_and_log_of_the_real_controller_agree(env):
    env["w"].verdicts = ["CHANGES_REQUESTED", "ACCEPTED"]
    add(env, "T1"); env["ctl"].tick(); deliver(env, "T1"); env["ctl"].tick()
    tree = env["p"].state / "worktrees" / "T1"
    (tree / "T1.txt").write_text("again"); deliver(env, "T1", "T1b.txt")
    env["now"][0] += 5; env["ctl"].tick()
    assert task(env, "T1")["task"] == "DONE"
    r = insights.collect(env["p"].state, {})
    assert r["incomplete_log"] == [] and r["unreadable_evidence"] == 0
    assert r["project"]["rework"]["change_requests"] == 1 and r["project"]["rework"]["extra_executions"] == 1
    assert r["project"]["first_pass"] == {"k": 0, "n": 1, "small_sample": True}


def tree_of(state):
    return {str(f.relative_to(state)): (f.stat().st_mtime_ns, hashlib.sha256(f.read_bytes()).hexdigest() if f.is_file() else "")
            for f in state.rglob("*")}


def test_command_on_empty_and_used_projects_changes_nothing(tmp_path):
    make_repo(tmp_path / "repo"); cli(tmp_path, "init")
    state = next((tmp_path / "xdg/dte").iterdir())
    before = tree_of(state)
    out = cli(tmp_path, "insights")
    assert out.returncode == 0 and "no task" in out.stdout, out.stderr
    assert tree_of(state) == before
    ledger(state, {"T1": done("T1", 0, 10)}, clean("T1"))
    (state / "api-usage.json").write_text('{"requests": 3, "tokens": 9}')
    (state / "mission.json").write_text('{"id": "M1", "phase": "FINAL", "gates": {"QA": {"state": "PASS"}}}')
    before = tree_of(state)
    data = json.loads(cli(tmp_path, "insights", "--json").stdout)
    assert data["project"]["integrated"] == 1 and data["api_usage"] == {"requests": 3, "tokens": 9}
    assert data["mission"] == {"id": "M1", "phase": "FINAL", "gates": {"QA": "PASS"}}
    text = cli(tmp_path, "insights").stdout
    assert "claude" in text and "1/1 *" in text and "3 requests" in text and "QA=PASS" in text
    assert tree_of(state) == before
