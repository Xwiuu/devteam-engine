"""The audit finds what was altered after the fact; the twin runs the real scheduler forward and writes nothing."""
import json
from pathlib import Path
import pytest
from dte import assurance, twin
from test_controller import add, deliver, env, task  # noqa: F401 (fixture)


@pytest.fixture
def done(env):
    add(env, "T1")
    env["ctl"].tick()
    deliver(env, "T1")
    for _ in range(4):
        env["ctl"].tick()
    assert task(env, "T1")["task"] == "DONE"
    return env


def states(e, tid="T1"):
    return {r["rule"]: r["state"] for r in assurance.collect(e["p"])["tasks"][tid]}


def test_an_untouched_record_holds(done):
    assert set(states(done).values()) == {assurance.OK}
    assert assurance.collect(done["p"])["verdict"] == assurance.OK


@pytest.mark.parametrize("rule,damage", [
    ("evidence is as it was written", lambda e, t: _edit(e["p"].state / t["evidence_refs"][0])),
    ("acceptance criteria unchanged since they were frozen", lambda e, t: (e["p"].state / "criteria/T1/criteria.json").write_text("{}")),
    ("candidate is in the current branch", lambda e, t: _ledger(e, candidate="0" * 40)),
    ("gates", lambda e, t: _ledger(e, quality={"gates": {"QA": {"state": "FAIL"}}})),
    ("review accepted, with its record", lambda e, t: _ledger(e, evidence_refs=[]))])
def test_each_alteration_is_found(done, rule, damage):
    damage(done, task(done, "T1"))
    assert states(done)[rule] == assurance.BROKEN and assurance.collect(done["p"])["verdict"] == assurance.BROKEN


def _edit(path):
    r = json.loads(path.read_text())
    r["data"]["extra"] = 1
    path.write_text(json.dumps(r))


def _ledger(e, **fields):
    path = Path(e["p"].state) / "state.json"
    data = json.loads(path.read_text())
    data["tasks"]["T1"].update(fields)
    path.write_text(json.dumps(data))


def test_requirements_are_traced_to_the_decision(done):
    sha = task(done, "T1")["candidate"]
    m = {"id": "M1", "kind": "build", "phase": "DONE", "sha": sha, "spec": {"acceptance": ["a", "b"]}, "gates": {"QA": {"state": "PASS"}},
         "decision": {"decision": "GO", "sha": sha, "acceptance": [{"item": 1, "evidence": "ran it"}]}}
    (done["p"].state / "mission.json").write_text(json.dumps(m))
    r = assurance.collect(done["p"])
    assert [x["state"] for x in r["requirements"]] == [assurance.OK, assurance.UNKNOWN]
    m["gates"]["QA"]["state"] = "FAIL"
    (done["p"].state / "mission.json").write_text(json.dumps(m))
    assert assurance.collect(done["p"])["verdict"] == assurance.BROKEN
    assert "BROKEN" in assurance.render(assurance.collect(done["p"]))


def test_nothing_recorded_is_not_a_pass(env):
    assert assurance.collect(env["p"])["verdict"] == assurance.UNKNOWN


# ---- twin
def t(deps=(), scope="x", state="PENDING", **more):
    return {"task": state, "delivery": "INTEGRATED" if state == "DONE" else "NONE", "deps": list(deps), "scope": [scope], "priority": 0, **more}


def test_without_history_it_counts_steps():
    tasks = {"A": t(scope="a"), "B": t(scope="b"), "C": t(["A", "B"], "c"), "D": t(["C"], "d")}
    r = twin.collect(tasks, 2)
    assert r["unit"] == "steps" and r["makespan"] == {1: 4.0, 2: 3.0, 3: 3.0, 4: 3.0, 5: 3.0, 6: 3.0}
    assert r["chain"] == ["A", "C", "D"] and "more adds nothing" in twin.render(r)


def test_reviews_queue_and_the_scope_is_held_until_integration():
    past = {"P": t(state="DONE", first_started=0, done_at=130, review_s=20, integration_s=10)}
    r = twin.collect({**past, "A": t(scope="a"), "B": t(scope="b")}, 2)
    assert (r["work"], r["after"]) == (100, 30) and r["makespan"][2] == 160      # 100 together, then 30 + 30
    r = twin.collect({**past, "A": t(scope="a"), "B": t(scope="a")}, 2)
    assert r["makespan"][2] == 260                                              # same file: one after the other


def test_what_can_never_start_is_named():
    r = twin.collect({"A": t(["B"]), "B": t(["A"]), "C": t(scope="c")}, 1)
    assert r["never"] == ["A", "B"] and [x["task"] for x in r["plan"]] == ["C"] and r["chain"] == ["C"]
