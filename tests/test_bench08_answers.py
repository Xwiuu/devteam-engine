"""Every answer of the CTO and the PE that stopped a benchmark, and the ways an answer can be broken, with SIMULATED agents
(docs/bench/08/report.md)."""
import json
from pathlib import Path

import pytest

from dte import answers, mission
from dte.claude import Claude
from test_bench07_final_gate import finals, go, said
from test_core import git
from test_s11_mission import SPEC, drive, step, team  # noqa: F401 (fixture)

EVIDENCE = Path(__file__).resolve().parents[1] / "docs/bench"
recorded = pytest.mark.skipif(not (EVIDENCE / "07/evidence").exists(), reason="the benchmark records are not part of the public tree")
GOOD = {"tasks": [step("a"), step("b"), step("c", ["a"])]}
CONTRACT = step("a")["contract"]
TEXT = json.dumps(GOOD)


def asked(team, name="plan.json"):
    return [text for _, n, text in team["w"].prompts if n == name]


def remembers(team, monkeypatch):
    """The CLI kept the conversation: what is resumed and with which words."""
    resumed = []

    def reviewer(session, prompt, resume=False):
        resumed.extend([(session, resume)] if resume else [])
        return ["claude", "--resume" if resume else "--session-id", session, prompt]
    monkeypatch.setattr(team["ctl"].agent, "reviewer", reviewer)
    monkeypatch.setattr(team["ctl"].agent, "has_session", lambda session: True)
    return resumed


# ---- the recorded blocks

@recorded
def test_bench07_the_first_plan_is_refused_with_the_place_and_the_cause():
    raw = (EVIDENCE / "07/evidence/a4-plan-1.txt").read_bytes()
    with pytest.raises(answers.Malformed) as e:
        answers.read("PLAN", raw)
    with pytest.raises(json.JSONDecodeError) as real:
        json.loads(raw)
    assert f"line {real.value.lineno} column {real.value.colno}" in str(e.value) and answers.HERE in str(e.value)


@recorded
def test_bench07_the_second_plan_is_read_as_it_was_meant():
    raw = (EVIDENCE / "07/evidence/a4-plan-2.txt").read_bytes()
    given, read = json.loads(raw)["tasks"], answers.read("PLAN", raw)["tasks"]
    assert all("tdd" in t and "tdd" not in t["contract"] for t in given)
    assert [t["contract"]["tdd"] for t in read] == [t["tdd"] for t in given] and not any("tdd" in t for t in read)


def test_bench07_the_mission_that_blocked_goes_on(team, monkeypatch):
    """Twice in the wrong form used up both attempts. The third answer was never asked for."""
    resumed = remembers(team, monkeypatch)
    team["w"].script["plan.json"] = [TEXT[:-3], TEXT.replace('"deps"', '"dependencies"'), GOOD]
    m = drive(team)
    assert m["phase"] == "DONE" and len({s for s, _ in resumed}) == 1 and len(resumed) == 2
    assert len(asked(team)) == 3 and "dependencies" in asked(team)[2]


def test_bench07_a_specification_with_objects_for_texts_is_told_where(team):
    team["w"].script["spec.json"] = [{**SPEC, "acceptance": [{"text": "files exist"}]}, SPEC]
    assert drive(team)["phase"] == "DONE" and "acceptance[0]: expected string, got object" in asked(team, "spec.json")[1]


def test_bench01_a_task_without_tdd_and_without_the_reason_is_corrected(team):
    bare = step("a"); bare["contract"] = {**CONTRACT, "tdd": {"required": False}}
    outside = {**step("a"), "tdd": {"required": False, "exception": "no behaviour"}}
    team["w"].script["plan.json"] = [{"tasks": [bare]}, {"tasks": [outside]}]
    m = drive(team)
    assert m["phase"] == "DONE" and "`exception`" in asked(team)[1]


# ---- form is not content

def test_a_wrong_form_uses_up_no_attempt_of_the_plan_and_the_other_way_round(team):
    bad = {"tasks": [{**step("a"), "scope": ["../x"]}]}
    team["w"].script["plan.json"] = ["not json", bad, "not json", GOOD]
    assert drive(team)["phase"] == "DONE" and len(asked(team)) == 4


@pytest.mark.parametrize("name,phase", [("spec.json", "SPEC"), ("plan.json", "PLAN"), ("decision.json", "FINAL")])
def test_the_recovery_of_the_form_has_an_end(team, monkeypatch, name, phase):
    remembers(team, monkeypatch)
    team["w"].script[name] = ["{"] * 50
    m = drive(team, 80)
    assert m["phase"] == "BLOCKED" and m["stopped_at"] == phase and len(asked(team, name)) == 1 + mission.RECOVERIES
    assert "line 1 column" in m["why"] and not m.get("decision")


def test_form_and_content_together_have_an_end(team):
    bad = {"tasks": [{**step("a"), "scope": ["../x"]}]}
    team["w"].script["plan.json"] = ["{", bad, "{", bad, "{", bad, "{"]
    m = drive(team, 80)
    assert m["phase"] == "BLOCKED" and len(asked(team)) <= mission.ATTEMPTS + mission.RECOVERIES


def test_a_new_phase_has_its_own_recoveries(team):
    team["w"].script["spec.json"] = ["{", "{", SPEC]
    team["w"].script["plan.json"] = ["{", "{", GOOD]
    assert drive(team)["phase"] == "DONE"


def test_a_conversation_that_was_lost_is_asked_from_the_start(team):
    team["w"].script["plan.json"] = ["{", GOOD]
    assert drive(team)["phase"] == "DONE" and "## Specification" in asked(team)[1] and "please create the two files" in asked(team)[1]


# ---- broken in every way

@pytest.mark.parametrize("raw,why", [
    (b"", "empty"), (b"  \n", "empty"), (b"not json", "line 1 column 1"), (b"[]", "expected object"), (b"null", "expected object"),
    (TEXT[:200].encode(), "ends before it is complete"), (TEXT[:-1].encode(), "ends before it is complete"),
    (b'{"tasks": [], "x": "abc', "ends before it is complete"),
    (TEXT.encode() + b"}", "line 1 column"), (b"\xff\xfe{}", "UTF-8"), (b"[" * 60000, "nested"),
    (b'{"tasks": ' + b"9" * 6000 + b"}", "number"), (b" " * (answers.LIMIT + 1), "at most"),
    (b'{"tasks": [], "tasks": [1]}', "`tasks` is given twice"), (b"{}", "`tasks` is missing"), (b'{"tasks": {}}', "expected array"),
])
def test_what_is_broken_is_refused_with_its_cause(raw, why):
    with pytest.raises(answers.Malformed, match=why.replace("`", "`")):
        answers.read("PLAN", raw)


@pytest.mark.parametrize("change,why", [
    ({"tdd": {"required": True, "tests": ["t"]}, "contract": {**CONTRACT, "tdd": {"required": False, "exception": "x"}}}, r"tasks\[0\]: unknown field `tdd`"),
    ({"gate": ["/etc/passwd"]}, r"tasks\[0\]: unknown field `gate`"),
    ({"contract": {**CONTRACT, "criteria": [{"id": "C1", "text": "t", "check": {"run": "true"}, "stdout": "x"}]}}, r"criteria\[0\]: unknown field `stdout`"),
    ({"contract": {**CONTRACT, "criteria": [{"id": "C1", "text": "t", "kind": "odd", "check": {"run": "true"}}]}}, "one of"),
    ({"contract": {**CONTRACT, "criteria": [{"id": "C1", "text": "t"}]}}, "exactly one of"),
    ({"scope": "a.txt"}, r"tasks\[0\].scope: expected array, got string"), ({"text": "x" * 4001}, "at most 4000"), ({"text": " "}, "empty"),
    ({"priority": True}, "expected integer"),
])
def test_a_task_in_the_wrong_form_names_the_field(change, why):
    with pytest.raises(answers.Malformed, match=why):
        answers.read("PLAN", json.dumps({"tasks": [{**step("a"), **change}]}).encode())


def test_all_that_is_wrong_is_said_at_once():
    with pytest.raises(answers.Malformed) as e:
        answers.read("PLAN", json.dumps({"tasks": [{**step("a"), "gate": 1}, {"id": "b"}]}).encode())
    assert all(x in str(e.value) for x in ("tasks[0]", "tasks[1]: `text` is missing", "tasks[1]: `contract` is missing"))


def test_an_answer_too_large_does_not_hang_the_mission(team):
    team["w"].script["plan.json"] = [json.dumps({**GOOD, "x": "y" * (2 << 20)}), GOOD]
    assert drive(team)["phase"] == "DONE" and "at most" in asked(team)[1]


# ---- nothing the owner asked for is lost on the way

def test_a_requirement_is_never_cut_or_dropped_in_silence(team):
    many, long = [f"r{n}" for n in range(31)], ["x" * 1001]
    team["w"].script["spec.json"] = [{**SPEC, "requirements": many}, {**SPEC, "acceptance": long}, {**SPEC, "requirements": many[:30]}]
    m = drive(team)
    assert m["phase"] == "DONE" and m["spec"]["requirements"] == many[:30]
    assert "at most 30" in asked(team, "spec.json")[1] and "at most 1000" in asked(team, "spec.json")[2]


def test_the_owners_words_are_in_every_question_also_after_a_recovery(team, monkeypatch):
    remembers(team, monkeypatch)
    team["w"].script["spec.json"].insert(0, "{"); team["w"].script["plan.json"].insert(0, "{"); team["w"].script["decision.json"].insert(0, "{")
    team["w"].script["decision.json"][1] = go(findings=[{"text": "the unreadable answer", "requirement": 0, "why": "only its form was wrong"}])
    assert drive(team)["phase"] == "DONE" and len(team["w"].prompts) == 6
    assert all("please create the two files" in text for _, _, text in team["w"].prompts)


# ---- the final gate is as strict as before

@pytest.mark.parametrize("raw", ['{"decision": "GO", "note": "port 1024 is refused", "decision": "GO"}', '{"decision": "GO", "note": "port 1024 is refused'])
def test_an_unreadable_decision_is_kept_and_has_to_be_settled(team, raw):
    team["w"].script["decision.json"] = [raw, go(), go()]
    m = drive(team)
    assert m["phase"] == "BLOCKED" and not m.get("decision") and "port 1024 is refused" in finals(team)[1]


def test_a_contradictory_decision_is_never_a_go(team):
    team["w"].script["decision.json"] = [go(requirements=said(1, met=False, evidence="1024 is refused"))]
    m = drive(team)
    assert m["phase"] == "PLAN" and m["refused"][0]["overruled"] and len(finals(team)) == 1


# ---- the CLI's own structured output

def envelope(**more):
    return {"type": "result", "subtype": "success", "is_error": False, "result": "", **more}


@pytest.fixture
def native(team, monkeypatch):
    """A CLI with --json-schema in a closed sandbox: its output, not a file of the agent, is the answer."""
    wrap = lambda argv, rw: argv
    wrap.autonomous = True
    team["ctl"].wrap, team["schemas"], open_ = wrap, [], team["w"].open
    monkeypatch.setattr(team["ctl"].agent, "structured", lambda: True, raising=False)

    def reviewer(session, prompt, resume=False, schema=None):
        return ["claude", "--resume" if resume else "--session-id", session, *(["--json-schema", json.dumps(schema)] if schema else []), prompt]

    def opened(name, row, argv, env, cwd):
        open_(name, row, argv, env, cwd)
        if "--json-schema" in argv:
            schema = json.loads(argv[argv.index("--json-schema") + 1])
            kind = "plan.json" if "tasks" in schema["required"] else "spec.json"
            team["w"].prompts.append((name, kind, argv[-1])); team["schemas"].append(schema)
            said_ = team["w"].script[kind].pop(0) if team["w"].script[kind] else None
            if said_ is not None:
                Path(argv[3]).write_text(said_ if isinstance(said_, str) else json.dumps(said_ if "type" in said_ else envelope(structured_output=said_)))
            team["w"].die(name)
    monkeypatch.setattr(team["ctl"].agent, "reviewer", reviewer); monkeypatch.setattr(team["w"], "open", opened)
    return team


def test_specification_and_plan_come_from_the_cli_and_the_decision_from_a_file(native):
    m = drive(native)
    assert m["phase"] == "DONE" and len(native["schemas"]) == 2
    spec, plan = asked(native, "spec.json")[0], asked(native)[0]
    assert "MISSION-OUTPUT" not in spec + plan and "MISSION-OUTPUT" in finals(native)[0]
    assert not list((native["p"].state / "missions/M1").glob("*.said*"))


def test_what_the_cli_accepted_is_checked_again_here(native):
    native["w"].script["plan.json"] = [{"tasks": [{**step("a"), "gate": ["/etc/passwd"]}]}, GOOD]
    assert drive(native)["phase"] == "DONE" and "unknown field `gate`" in asked(native)[1]


def test_a_cli_that_gave_up_on_the_form_is_a_wrong_form(native):
    tired = envelope(subtype="error_max_structured_output_retries", is_error=True, errors=["Output does not match required schema: /tasks: must be array"])
    native["w"].script["plan.json"] = [tired] * 9
    m = drive(native)
    assert m["phase"] == "BLOCKED" and "/tasks: must be array" in m["why"] and len(asked(native)) == 1 + mission.RECOVERIES


@pytest.mark.parametrize("nothing", ["", "{", "null", envelope(), envelope(is_error=True, structured_output=GOOD), None])
def test_a_cli_that_ended_without_an_answer_uses_up_an_attempt(native, nothing):
    native["w"].script["plan.json"] = [nothing] * 9
    m = drive(native)
    assert m["phase"] == "BLOCKED" and "ended without giving plan.json" in m["why"] and len(asked(native)) == mission.ATTEMPTS


def test_the_form_given_to_the_cli_is_the_one_checked_here_and_no_prompt_repeats_it(native):
    drive(native)
    assert native["schemas"] == [answers.schema("SPEC", solo=True, native=True), answers.schema("PLAN", native=True)]
    assert '"criteria": [{' not in asked(native)[0] and asked(native, "spec.json")[0].count(mission.LIMITS) == 1


@recorded
def test_a_recorded_plan_passes_the_schema_after_it_is_read():
    read = answers.read("PLAN", (EVIDENCE / "07/evidence/a4-plan-2.txt").read_bytes())
    assert answers.problems(read, answers.schema("PLAN")) == []


def test_the_adapter_asks_for_structured_output_only_when_given_a_form(tmp_path, monkeypatch):
    argv = Claude("m").reviewer("sid", "PROMPT", schema={"type": "object"})
    assert argv[argv.index("--json-schema") + 1] == '{"type": "object"}' and "-p" in argv and "--safe-mode" in argv and argv[-1] == "PROMPT"
    assert "-p" not in Claude("m").reviewer("sid", "PROMPT")
    for text, has in (("--json-schema <schema>", True), ("nothing of the kind", False)):
        cli = tmp_path / f"cli-{has}"; cli.write_text(f"#!/bin/sh\necho '{text}'\n"); cli.chmod(0o755)
        monkeypatch.setenv("DTE_CLAUDE_BIN", str(cli))
        assert Claude("m").structured() is has
    monkeypatch.setenv("DTE_CLAUDE_BIN", str(tmp_path / "absent"))
    assert Claude("m").structured() is False


# ---- found by the independent review, each reproduced before its fix

RARE = {"text": "port 1024 is refused, the owner accepts it", "requirement": 1}
LONG = said(1, evidence="x" * 3900)


@pytest.mark.parametrize("raw", [
    json.dumps(go(decision="NO_GO", acceptance=LONG, requirements=LONG, findings=[RARE]))[:-1] + ', "note": "again"}',
    json.dumps(go(acceptance=LONG, requirements=LONG, findings=[RARE]))[:-1],
    json.dumps(go(acceptance=LONG, findings=[RARE, {"text": "cut"}]))[:-12],
    json.dumps(go(findings=[RARE])).replace('"note"', "note"),
    json.dumps(go(findings=[RARE], pad="x" * 210_000)),
    '{"findings": [{"text": "port 1024 is refused", "requirement": 1, "requirement": 0, "why": "x"}], "decision": "GO", "note": "n"}',
    '{"requirements": [{"item": 1, "met": false, "met": true, "evidence": "port 1024 is refused"}], "decision": "GO", "note": "n"}',
    '{"note": "' + "x" * 9000 + ' port 1024 is refused", "decision": "NO_GO"',
])
def test_a_departure_in_a_decision_that_cannot_be_read_refuses_the_candidate(team, raw):
    team["w"].script["decision.json"] = [raw, go(findings=[{"text": "unreadable answer", "requirement": 0, "why": "form"}])]
    m = drive(team)
    assert m["phase"] == "PLAN" and len(finals(team)) == 1 and "port 1024 is refused" in " ".join(m["refused"][0]["departures"])


def test_a_finding_that_is_itself_broken_still_refuses(team):
    raw = json.dumps(go(acceptance=LONG, requirements=LONG, findings=[]))[:-2] + '{"text": "port 1024 is refused" "requirement": 1}]}'
    team["w"].script["decision.json"] = [raw, go(), go()]
    m = drive(team)
    assert m["phase"] == "PLAN" and "port 1024 is refused" in m["refused"][0]["departures"][0]


def test_a_decision_too_large_to_be_read_is_for_the_owner(team):
    team["w"].script["decision.json"] = [json.dumps(go(pad="x" * (2 << 20))), go()]
    m = drive(team)
    assert m["phase"] == "BLOCKED" and "too large" in m["why"] and len(finals(team)) == 1


@pytest.mark.parametrize("where", ["native", "team"])
def test_half_a_character_is_a_wrong_form_and_not_an_endless_error(where, request):
    t = request.getfixturevalue(where)
    t["w"].script["spec.json"] = [{**SPEC, "objective": "\ud83d"}, SPEC]
    assert drive(t)["phase"] == "DONE" and "half a character" in asked(t, "spec.json")[1]


def test_an_answer_that_arrives_while_the_controller_looks_is_not_lost(native, monkeypatch):
    late, real = [], native["ctl"].procs.snapshot
    native["w"].script["spec.json"] = [None, SPEC]

    def snapshot():
        m = mission.load(native["p"].state)
        if m["phase"] == "SPEC" and m.get("asked") and not late:
            session = native["s"].load()["roles"]["CTO"]
            late.append((native["p"].state / "missions/M1" / f"{session}.said").write_text(json.dumps(envelope(structured_output=SPEC))))
        return real()
    monkeypatch.setattr(native["w"], "snapshot", snapshot)
    assert drive(native)["phase"] == "DONE" and late and len(asked(native, "spec.json")) == 1


@pytest.mark.parametrize("spec", [{"objective": "o", "questions": ["CSV or JSON?"]}, {**SPEC, "acceptance": [], "questions": ["CSV or JSON?"]}])
def test_a_question_to_the_owner_needs_no_invented_acceptance(team, spec):
    team["w"].script["spec.json"] = [spec]
    assert drive(team)["phase"] == "WAITING_OWNER"


@pytest.mark.parametrize("spec", [{**SPEC, "acceptance": []}, {"objective": "o", "acceptance": ["a"]}])
def test_a_specification_without_questions_needs_both_lists(spec):
    with pytest.raises(answers.Malformed, match="acceptance|requirements"):
        answers.read("SPEC", json.dumps(spec).encode())


def test_the_cli_is_told_that_code_needs_tdd_and_every_criterion_a_check():
    task_ = answers.schema("PLAN", native=True)["properties"]["tasks"]["items"]["properties"]["contract"]
    criterion = task_["properties"]["criteria"]["items"]
    assert "tdd" in task_["required"] and "required: true" in task_["properties"]["tdd"]["description"]
    assert "check" in criterion["required"] and not {"tests", "justification"} & set(criterion["properties"])


def test_a_long_scope_is_refused_and_not_cut():
    with pytest.raises(answers.Malformed, match="at most 30"):
        answers.read("PLAN", json.dumps({"tasks": [{**step("a"), "scope": [f"f{n}" for n in range(31)]}]}).encode())


def test_the_agent_is_given_a_pipe_and_never_the_file_of_its_answer(tmp_path):
    import subprocess
    said_ = tmp_path / "s.said"
    subprocess.run(["sh", "-c", mission.SAVED, str(said_), "SESSION", "sh", "-c", "readlink /proc/self/fd/1; head -c 3000000 /dev/zero"], check=True, stdout=subprocess.DEVNULL)
    assert said_.read_bytes().startswith(b"pipe:") and said_.stat().st_size == mission.SAID


# ---- second round of the review

SAYS = "port 1024 is refused although the owner accepts it"
QUOTE = 'It prints "bad port" and exits 2.'


@pytest.mark.parametrize("raw", [
    '{"decision":"GO","note":"n","requirements":[{"item":1,"met":false,"evidence":"%s. %s"}],"findings":[]}' % (SAYS, QUOTE),
    '{"decision":"GO","note":"%s","findings":[{"text":"%s. %s","requirement": [0, 1]}]}' % (QUOTE, SAYS, QUOTE),
    "{'decision': 'NO_GO', 'note': '%s', 'findings': []}" % SAYS,
    "{'decision': 'GO', 'note': 'n', 'requirements': [{'item': 1, 'met': False, 'evidence': '%s'}]}" % SAYS,
])
def test_the_broken_object_is_the_one_that_reports_the_departure(team, raw):
    team["w"].script["decision.json"] = [raw, go()]
    m = drive(team)
    assert m["phase"] == "PLAN" and len(finals(team)) == 1 and SAYS in " ".join(m["refused"][0]["departures"])


def test_an_unreadable_go_is_shown_whole_or_left_to_the_owner(team):
    pad = "y" * 9000
    raw = '{"decision":"GO","note":"%s. %s","acceptance":[{"item":1,"met":true,"evidence":"%s"}],"findings":[]}' % (SAYS, QUOTE, pad)
    team["w"].script["decision.json"] = [raw, go(), go()]
    m = drive(team)
    assert m["phase"] == "BLOCKED" and SAYS in finals(team)[1] and pad in finals(team)[1]


def test_an_unreadable_go_too_long_to_be_shown_is_for_the_owner(team):
    team["w"].script["decision.json"] = ['{"decision":"GO","note":"%s" x' % ("y" * 30_000), go()]
    m = drive(team)
    assert m["phase"] == "BLOCKED" and "`dte retry`" in m["why"] and len(finals(team)) == 1


@pytest.mark.parametrize("raw", ['{"decision":"GO","note":"n","requirements":[{"item":1,"met":true,"evidence":"e"}],"findings":[{"text":"t","requirement":0,"why":"2 names"}]',
                                 '{"decision":"GO","note":"n","x":[{"met": "true"}],"findings":[{"text":"t","requirement":"0","why":"w"}],}'])
def test_correct_work_is_not_refused_for_a_form(raw):
    assert answers.reported(raw) == []


@pytest.mark.parametrize("name", ["spec.json", "plan.json", "decision.json"])
def test_deep_nesting_is_a_wrong_form_and_not_an_endless_error(team, name):
    deep = '{"x": ' + '{"a":' * 31000 + "1" + "}" * 31001
    team["w"].script[name] = [deep] * 9
    m = drive(team, 60)
    assert m["phase"] == "BLOCKED" and len(asked(team, name)) <= 1 + mission.RECOVERIES


def test_deep_nesting_from_the_cli_is_a_wrong_form(native):
    deep = '{"x": ' + '{"a":' * 31000 + "1" + "}" * 31001
    native["w"].script["plan.json"] = [json.dumps(envelope(structured_output=0)).replace('"structured_output": 0', f'"structured_output": {deep}')] * 9
    m = drive(native, 60)
    assert m["phase"] == "BLOCKED" and len(asked(native)) <= 1 + mission.RECOVERIES


@pytest.mark.parametrize("text", ["{" * (1 << 20), '{"a":' * 200_000 + "9" * 5000, '"met":' * 170_000, '"requirement":[' * 70_000, '"decision"' + " " * (1 << 20)])
def test_a_hostile_decision_is_read_quickly(text):
    import time
    began = time.monotonic(); answers.reported(text)
    assert time.monotonic() - began < 3
