"""The final decision answers to the owner's words, and nothing green stands in for them (docs/bench/07/diagnosis.md).
In BENCH-06 the CTO wrote an acceptance item that contradicted the owner, everything passed it, and the departure it saw
in the end was approved as "non-blocking"."""
import json

import pytest

from dte import assurance, delivery, mission, profiles, quality, release, review
from test_core import git
from test_controller import add, deliver, env, task  # noqa: F401 (fixture)
from test_failover import multi  # noqa: F401 (fixture)
from test_s11_mission import SPEC, drive, step, team  # noqa: F401 (fixture)

TEXT = """Accept ports in `probe`.

Required behaviour:
1. Ports 1 to 1024
   are accepted.
2. Port 0 is refused.

Constraints: no new dependency."""
OWED = ["Accept ports in `probe`.", "Required behaviour: 1. Ports 1 to 1024 are accepted.", "2. Port 0 is refused.", "Constraints: no new dependency."]
RARE = "port 1024 is refused, although the owner accepts it; fail-closed, non-blocking"


def go(**more):
    return {"decision": "GO", "note": "all gates are green", **more}


def said(n, met=True, evidence="ran it"):
    return [{"item": i, "met": met, "evidence": evidence} for i in range(1, n + 1)]


def asks(team, text=TEXT):
    m = mission.load(team["p"].state); m["text"] = text; mission.save(team["p"].state, m)


def finals(team): return [text for _, name, text in team["w"].prompts if name == "decision.json"]


def correcting(team, *decisions):
    team["w"].script["decision.json"] = list(decisions)
    team["w"].script["plan.json"].append({"tasks": [step("fix", ["a"])]})
    return drive(team, 80)


def test_the_owners_words_are_the_items_and_no_one_rewrites_them():
    assert mission.owed({"text": TEXT, "answers": []}) == OWED
    assert mission.owed({"text": "do\nit well\n- a\n- b", "answers": [{"questions": ["which?"], "answer": "both"}]}) == [
        "do it well", "- a", "- b", "The owner answered ['which?']: both"]
    assert mission.owed({"text": "Accept these:\n- a\n- b\nRefuse these:\n- c\n- d"}) == ["Accept these: - a", "- b", "Refuse these: - c", "- d"]


def test_the_final_decision_is_asked_about_each_of_the_owners_items(team):
    asks(team); m = drive(team)
    told = finals(team)[0]
    assert m["phase"] == "DONE" and all(f"\n{n}. {x}" in told for n, x in enumerate(OWED, 1))
    assert [r["item"] for r in m["decision"]["requirements"]] == [1, 2, 3, 4]


@pytest.mark.parametrize("requirement", [2, "2", "R2", [2, 3], 99])
def test_a_departure_the_cto_calls_harmless_refuses_the_candidate(team, requirement):
    """BENCH-06 A3: every test and every acceptance item green, the departure known, and a GO."""
    asks(team)
    m = correcting(team, go(findings=[{"text": RARE, "requirement": requirement}]), go(settled=said(1)))
    refused = m["refused"][0]
    assert m["phase"] == "DONE" and refused["decision"] == "NO_GO" and refused["overruled"] and RARE in refused["departures"][0]
    assert RARE in [t for _, name, t in team["w"].prompts if name == "plan.json"][1] and RARE in finals(team)[1]
    assert refused["sha"] != m["decision"]["sha"] and m["decision"]["decision"] == "GO"


@pytest.mark.parametrize("field", ["requirements", "acceptance"])
def test_an_item_said_not_to_be_met_refuses_a_go(team, field):
    m = correcting(team, go(**{field: said(1, met=False, evidence="1024 is refused")}), go(settled=said(1)))
    assert m["refused"][0]["overruled"] and "1024 is refused" in m["refused"][0]["departures"][0]


def test_the_same_departure_is_never_asked_about_again_on_the_same_commit(team):
    """Asking again would teach the model to leave it out."""
    team["w"].script["decision.json"] = [go(findings=[{"text": RARE, "requirement": 1}])]
    m = drive(team)
    assert len(finals(team)) == 1 and m["phase"] == "PLAN" and not m.get("decision")


@pytest.mark.parametrize("settled", [None, [], said(1, evidence=" ")])
def test_a_departure_stays_open_until_it_is_shown_to_be_settled(team, settled):
    second = go() if settled is None else go(settled=settled)
    m = correcting(team, go(findings=[{"text": RARE, "requirement": 1}]), {**second, "settled": settled}, {**second, "settled": settled})
    assert m["phase"] == "BLOCKED" and not m.get("decision") and "settled" in m["why"]


def test_a_departure_that_is_still_there_refuses_again(team):
    m = correcting(team, go(findings=[{"text": RARE, "requirement": 1}]), go(settled=said(1, met=False, evidence="still refused")))
    assert len(m["refused"]) == 2 and "still refused" in m["refused"][1]["departures"][0]


def test_a_plain_no_go_must_be_settled_too(team):
    m = correcting(team, {"decision": "NO_GO", "note": "a line is too long"}, go(settled=[]), go(settled=[]))
    assert m["phase"] == "BLOCKED" and "settled" in m["why"]


@pytest.mark.parametrize("reply", [go(requirements=[]), go(requirements=said(3)), go(findings=None), go(findings=[{"text": "odd"}]),
                                   go(findings=[{"text": "odd", "requirement": 0}]), go(findings=[{"text": "", "requirement": 0, "why": "x"}])])
def test_a_go_that_leaves_something_unsaid_is_not_a_go(team, reply):
    asks(team); team["w"].script["decision.json"] = [reply, reply]
    m = drive(team)
    assert m["phase"] == "BLOCKED" and not m.get("decision")


def test_a_finding_that_is_no_departure_needs_a_reason_and_is_shown_to_the_owner(team):
    team["w"].script["decision.json"] = [go(findings=[{"text": "the helper has a long name", "requirement": 0, "why": "nobody asked about names"}])]
    m = drive(team)
    assert m["phase"] == "DONE" and "long name" in mission.report(team["p"], team["ctl"].tasks())


def test_a_finding_that_is_only_in_the_note_is_never_a_go(team):
    noted = go(note="Fine. Non-blocking finding: port 1024 is refused.")
    team["w"].script["decision.json"] = [noted] * 3
    m = drive(team)
    assert m["phase"] == "BLOCKED" and not m.get("decision") and len(finals(team)) == 3 and "findings" in finals(team)[1].split("was refused")[1]


ODD = [{"findings": [{"text": RARE, "requirement": 1}, {"text": "odd"}]}, {"requirements": said(1, met=False), "withdraw": [{"item": "1"}]},
       {"requirements": said(1, met=False), "findings": "x"}, {"requirements": said(1, met=False)[0]}, {"requirements": said(1, met=False), "sha": "0" * 40}, {"requirements": said(1, met=False), "note": ""},
       *({"requirements": said(1, met=x)} for x in ("false", "no", 0, None, [], "partially"))]


@pytest.mark.parametrize("decision", ["GO", "NO_GO", "NO-GO", None])
@pytest.mark.parametrize("reply", ODD)
def test_what_is_badly_written_never_erases_a_departure(team, decision, reply):
    """Found by the independent review: the whole answer was asked for again, and the next one said nothing of it."""
    team["w"].script["decision.json"] = [go(**{**reply, "decision": decision}), go()]
    m = drive(team)
    assert m["phase"] == "PLAN" and m["refused"][0]["departures"] and len(finals(team)) == 1


def test_a_departure_is_not_talked_away_without_changing_the_code(team):
    """Found by the independent review: the PE said "it is fine", and the very commit that was refused got its GO."""
    team["w"].script["decision.json"] = [go(findings=[{"text": RARE, "requirement": 1}]), go()]
    team["w"].script["plan.json"].append({"tasks": [], "reply": "it is fine"})
    m = drive(team, 80)
    assert m["phase"] == "BLOCKED" and "for the owner to decide" in m["why"] and RARE in m["why"] and not m.get("decision")
    sha, asked = m["sha"], len(finals(team))
    mission.retry(team["p"]); m = drive(team, 80)                    # a false alarm is not a dead end: the owner has it judged again
    assert m["phase"] == "DONE" and m["sha"] == sha and m["decision"]["settled"] and "owner has seen" in finals(team)[asked]


@pytest.mark.parametrize("first", [go(findings=[{"text": "1024 is refused", "requirement": "Ports"}]), go(findings=["1024 is refused"]),
                                   go(note="Non-blocking: 1024 is refused."), {"decision": "NO_GO", "note": "1024 is refused", "sha": "0" * 40},
                                   {"decision": "maybe", "note": "1024 is refused"}, go(requirements=["item 1 not met: 1024 is refused"]),
                                   go(requirements={"1": {"met": False, "evidence": "1024 is refused"}}), '{"decision": "GO", 1024 is refused',
                                   go(requirements=[{"item": 1, "evidence": "not met: 1024 is refused"}]), '["1024 is refused"]'])
def test_what_an_unusable_answer_mentioned_has_to_be_settled_by_the_next(team, first):
    """Found by the independent review: the next session was told about the format, never about what had been noticed."""
    team["w"].script["decision.json"] = [first, go(), go()]
    m = drive(team)
    assert m["phase"] == "BLOCKED" and not m.get("decision") and "1024 is refused" in finals(team)[1]


def test_a_no_go_for_something_else_keeps_what_had_been_noticed(team):
    first = go(findings=[{"text": "1024 is refused", "requirement": "Ports"}])
    team["w"].script["decision.json"] = [first, {"decision": "NO-GO", "note": "a line is too long"}, go()]
    team["w"].script["plan.json"].append({"tasks": [], "reply": 7})
    m = drive(team, 80)
    assert m["phase"] == "BLOCKED" and "1024 is refused" in m["why"] and "for the owner" in m["why"] and not m.get("decision")
    assert len(mission._noticed(n := {}, [f"t{i}" for i in range(30)]) or n["noticed"]) == 10 and "t29" in n["noticed"][-1]


def test_what_was_noticed_and_then_explained_does_not_stop_correct_work(team):
    team["w"].script["decision.json"] = [go(note="No non-blocking findings."), go(findings=[{"text": "none", "requirement": 0, "why": "there was nothing"}])]
    m = drive(team)
    assert m["phase"] == "DONE" and "noticed" not in m


def test_a_go_answers_every_remark_of_the_reviewer(team):
    real = mission.active
    drive(team, 3)
    team["w"].script["decision.json"] = [go(), go(findings=[{"text": "seen", "requirement": 0, "why": "no item is about it"}])]
    for _ in range(40):
        for t in real(mission.load(team["p"].state), team["ctl"].tasks())[:1]:
            team["s"].update(t, remarks=["C1: 1024 is refused"])
        if (m := drive(team, 1))["phase"] in ("DONE", "BLOCKED"):
            break
    assert m["phase"] == "DONE" and "1024 is refused" in finals(team)[0] and "1 remark(s)" in finals(team)[1]
    long = mission._to_classify({"tasks": ["a"], "noticed": ["n"]}, {"a": {"task": "DONE", "remarks": ["x" * 600] * 40}})
    assert len(long) == 41 and sum(map(len, long)) < 9000                   # what is counted is shown


def test_a_new_plan_during_a_correction_still_names_what_is_open(team):
    team["w"].script["decision.json"] = [go(findings=[{"text": RARE, "requirement": 1}]), go()]
    team["w"].script["plan.json"] += [{"tasks": [step("fix")]}, {"tasks": [step("fix2")]}]
    while not mission.load(team["p"].state).get("refused"):
        drive(team, 1)
    while team["s"].load()["tasks"].get("M1-fix", {}).get("task") != "RUNNING":
        team["ctl"].tick()
    team["s"].update("M1-fix", stuck="plan", attention="cannot be done")
    m = drive(team, 80)
    plans = [t for _, name, t in team["w"].prompts if name == "plan.json"]
    assert m["phase"] == "DONE" and len(plans) == 3 and "THIS IS A NEW PLAN" in plans[2] and RARE in plans[2]


def test_a_profile_without_a_test_command_has_no_suite_to_cite(team):
    profiles.save(team["p"].state, {"name": "own"})
    assert mission._suite(team["ctl"], {"sha": "a" * 40}) == "" and mission.defaults({"name": "own"}) == {}


# ---- the specification may be what is wrong
def test_an_acceptance_item_that_contradicts_the_owner_is_withdrawn_only_with_a_refusal(team):
    team["w"].script["spec.json"] = [{**SPEC, "acceptance": ["files exist", "port 1024 is refused"]}]
    asks(team)
    m = correcting(team, go(withdraw=[{"item": 2, "requirement": 2, "why": "1024 is inside 1 to 1024"}]), go(settled=said(1), acceptance=said(1)))
    assert m["phase"] == "DONE" and len(m["refused"]) == 1 and "1024 is inside" in m["refused"][0]["departures"][0]
    planned = [t for _, name, t in team["w"].prompts if name == "plan.json"][1]
    assert "\n2. port 1024 is refused" not in finals(team)[1] and "withdrawn" in planned
    rows = mission.load(team["p"].state)["spec"]
    assert rows["acceptance"][1] == "port 1024 is refused" and "1024 is inside" in rows["withdrawn"]["2"]      # the record keeps both
    traced = assurance.collect(team["p"])["requirements"]
    assert any("withdrawn" in x["evidence"] for x in traced) and all(x["state"] == "OK" for x in traced)


@pytest.mark.parametrize("bad", [{"item": 9, "requirement": 1, "why": "x"}, {"item": 1, "requirement": 0, "why": "x"}, {"item": 1, "requirement": 1, "why": ""},
                                 {"item": 1, "requirement": 50, "why": "x"}])
def test_an_item_is_not_withdrawn_without_the_owners_item_it_contradicts(team, bad):
    team["w"].script["decision.json"] = [go(withdraw=[bad])] * 2
    m = drive(team)
    assert m["phase"] == "BLOCKED" and not m["spec"].get("withdrawn")


def test_a_mission_too_long_to_be_kept_whole_is_refused(team):
    m = mission.load(team["p"].state); m["phase"] = "DONE"; mission.save(team["p"].state, m)
    with pytest.raises(ValueError, match=f"at most {mission.MAX_TEXT}"):
        mission.submit(team["p"], team["s"], "x" * (mission.MAX_TEXT + 1))


def test_what_the_reviewer_only_remarked_reaches_the_final_decision(env):
    add(env, "T1"); env["ctl"].tick(); deliver(env, "T1")
    t = task(env, "T1")
    env["ctl"].judged("T1", {**t, "candidate": "a" * 40}, {"decision": "ACCEPTED", "note": "ok", "reviewer": "PE",
                      "defects": [quality.defect("C1", "1024 is refused", "minor", "probe 1024")]}, "ref")
    assert task(env, "T1")["remarks"] == ["C1: 1024 is refused"] and not task(env, "T1")["defects"]


def test_everyone_is_told_that_limits_have_two_sides_and_whose_words_win(team):
    drive(team)
    by = {name: text for _, name, text in reversed(team["w"].prompts)}
    assert all("both sides" in by[name] for name in ("spec.json", "plan.json", "decision.json")) and "both sides" in " ".join(review.CHECKLIST)
    assert "contradicts" in team["ctl"].asked("M1-a", "")


# ---- the same suite on the same commit
SUITE = "echo x >> {log}; printf '<testsuite tests=\"{n}\"/>' > \"$DTE_REPORT\""


def candidate(env, tmp_path, ignore="build/\n"):
    repo = env["p"].repo
    (repo / ".gitignore").write_text(ignore); (repo / "kept").write_text("x"); git(repo, "add", "-A"); git(repo, "commit", "-qm", "ignore")
    head, tree = git(repo, "rev-parse", "HEAD"), tmp_path / "tree"
    git(repo, "worktree", "add", "-q", "-b", "dte/T9", str(tree))
    (tree / "code").write_text("x"); git(tree, "add", "-A"); git(tree, "commit", "-qm", "n")

    def verify(cache, name, command, check="true", files=()):
        d = tmp_path / name
        digest = delivery.freeze_criteria(d, command, files, contract={"objective": name, "criteria": [{"id": "C1", "text": name, "check": {"run": check}}]})
        return delivery.verify(repo, tree, "dte/T9", git(tree, "rev-parse", "HEAD"), ["code"], d, digest, tmp_path / "v/verify", head, lambda a, rw: a, cache=cache)[1]
    return verify


def test_a_suite_that_passed_on_this_commit_is_not_run_again_by_a_later_verification(env, tmp_path):
    log, own, cache, verify = tmp_path / "log", tmp_path / "own", {}, candidate(env, tmp_path)
    command = SUITE.format(log=log, n=5)
    verify(cache, "one", command, f"echo 1 >> {own}")
    assert verify(cache, "two", command, f"echo 2 >> {own}")["tests"] == 5
    assert log.read_text() == "x\n" and own.read_text() == "1\n2\n"                        # each task's own checks always run
    verify(cache, "other", command + " # other")
    (tmp_path / "helper").write_text("1"); verify(cache, "files", command, files=[tmp_path / "helper"])
    git(tmp_path / "tree", "commit", "-q", "--allow-empty", "-m", "another commit"); verify(cache, "commit", command)
    assert len(log.read_text().split()) == 4


def test_a_result_is_not_kept_when_the_run_changed_the_commits_files(env, tmp_path):
    log, cache, verify = tmp_path / "log", {}, candidate(env, tmp_path)
    command = "echo y >> kept; " + SUITE.format(log=log, n=5)
    verify(cache, "one", command); verify(cache, "two", command)
    assert log.read_text() == "x\nx\n"


def test_an_altered_or_failed_result_is_not_reused(env, tmp_path):
    log, cache, verify = tmp_path / "log", {}, candidate(env, tmp_path)
    verify(cache, "one", SUITE.format(log=log, n=5))
    for k in cache:
        cache[k]["value"] = json.loads(json.dumps(cache[k]["value"]).replace("5", "6"))
    verify(cache, "two", SUITE.format(log=log, n=5))
    for name in ("f1", "f2"):
        with pytest.raises(delivery.Refused):
            verify(cache, name, f"echo x >> {log}; false")
    assert len(log.read_text().split()) == 4


def test_a_real_failure_ends_the_life_of_an_earlier_pass(env, tmp_path):
    """Found by the independent review: a flaky suite passed, failed for real, and the old pass was used again."""
    flaky, cache, verify = tmp_path / "flaky", {}, candidate(env, tmp_path)
    command = f"test ! -e {flaky} && printf '<testsuite tests=\"1\"/>' > \"$DTE_REPORT\""
    verify(cache, "one", command); flaky.write_text("x")
    for name, check in (("two", "false"), ("three", "true")):
        with pytest.raises(delivery.Refused, match="acceptance failed"):
            verify(cache, name, command, check)


def test_a_check_that_needs_the_build_gets_a_real_run_before_it_is_believed_to_fail(env, tmp_path):
    log, cache, verify = tmp_path / "log", {}, candidate(env, tmp_path)
    command = f"mkdir -p build && echo x > build/app; {SUITE.format(log=log, n=5)}"
    verify(cache, "one", command); verify(cache, "two", command, "cat build/app")
    assert log.read_text() == "x\nx\n"
    with pytest.raises(delivery.Refused, match="C1"):
        verify(cache, "three", command, "false")


def test_the_qa_gate_cites_the_controllers_own_run_of_that_commit_and_only_that(team, monkeypatch):
    ran, real = [], delivery.run_acceptance
    monkeypatch.setattr(delivery, "run_acceptance", lambda command, *a, **k: ran.append(command) or real(command, *a, **k))
    m = drive(team)
    test = profiles.load(team["p"].state)["test"]
    assert m["phase"] == "DONE" and m["gates"]["QA"]["state"] == "PASS" and "already passed on this commit" in m["gates"]["QA"]["evidence"]
    ctl, kept = team["ctl"], lambda **k: mission._suite(team["ctl"], {**m, **k})
    assert test in ran and kept() and not kept(sha=m["base"])
    monkeypatch.setattr(delivery, "environment", lambda wrap: "another")
    assert not kept()


def test_commands_the_owner_configured_are_always_run(team):
    log = team["p"].state / "qa-ran"
    release.set_check(team["p"], "QA", f"echo x >> {log}")
    m = drive(team)
    assert m["phase"] == "DONE" and log.read_text() == "x\nx\n"          # before the mission and on the candidate
