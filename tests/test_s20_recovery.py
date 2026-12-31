"""S20: failures of the provider are recognised and recovered, credentials do not spread, research has its lead.
Real git and the real hook command; processes, panes and providers SIMULATED."""
import json, os, subprocess
from datetime import datetime, timezone

import pytest

from dte import failure, mission, quality
from dte.claude import REPORT, Claude
from dte.controller import COOLDOWN, MAX_WAITS
from dte.records import Records
from test_controller import env  # noqa: F401  (fixture)
from test_core import git
from test_failover import Fake, fail, launches, multi, start, task  # noqa: F401  (fixture)
from test_s08_quality import GOOD, NEW, quality_env, run  # noqa: F401  (fixture)
from test_s11_mission import SPEC, drive, team  # noqa: F401  (fixture)

SID = "0b0b0b0b-0000-4000-8000-000000000001"
FAKE = "sk-ant-" + "oat01-" + "Ab9_" * 12


@pytest.fixture
def cli(tmp_path, monkeypatch):
    """What the real CLI does with our settings: runs the hook's command with the event on its input."""
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    agent = Claude("haiku", tmp_path / "state")

    def hook(error, text):
        argv = agent.worker(SID, "go", False)
        settings = json.loads(argv[argv.index("--settings") + 1])
        command = settings["hooks"]["StopFailure"][0]["hooks"][0]["command"]
        event = {"hook_event_name": "StopFailure", "session_id": SID, "error": error, "last_assistant_message": text}
        subprocess.run(["sh", "-c", command], input=json.dumps(event), text=True, check=True, env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)})
    return agent, hook, tmp_path


# messages as the real CLI 2.1.358 gave them to the hook (docs/dte-s20/evidence/stopfailure.txt)
@pytest.mark.parametrize("error,text,kind", [
    ("rate_limit", "API Error: Server is temporarily limiting requests (not your usage limit) · slow down", failure.RATE_LIMITED),
    ("authentication_failed", "Please run /login · API Error: 401 invalid token", failure.AUTH_REQUIRED),
    ("server_error", "API Error: 500 Internal server error.", failure.PROVIDER_UNAVAILABLE),
    ("authentication_failed", f"API Error: 403 {failure.OWN_LIMIT}", failure.PROJECT_LIMIT)])
def test_the_documented_hook_is_enough_without_the_transcript(cli, error, text, kind):
    agent, hook, _ = cli
    assert agent.failure(SID, 0) is None and agent.ended(SID, 0) is None
    hook(error, text)
    assert agent.failure(SID, 0) == kind and agent.ended(SID, 0)
    assert agent.failure(SID, 4e9) is None                                 # said before this execution began
    assert agent.failure("another-session", 0) is None


def test_a_conversation_that_went_on_is_not_failing(cli):
    agent, hook, home = cli
    hook("rate_limit", "slow down")
    d = home / ".claude/projects/x"; d.mkdir(parents=True)
    later = datetime.fromtimestamp((home / f".claude/{REPORT}/{SID}.json").stat().st_mtime + 5, timezone.utc).isoformat()
    (d / f"{SID}.jsonl").write_text(json.dumps({"type": "assistant", "timestamp": later, "message": {"content": []}}) + "\n")
    assert agent.failure(SID, 0) is None and agent.ended(SID, 0) is None


def test_a_broken_or_linked_report_is_no_report(cli):
    agent, _, home = cli
    d = home / ".claude" / REPORT; d.mkdir(parents=True)
    (d / f"{SID}.json").write_text("{")
    assert agent.failure(SID, 0) is None
    (d / f"{SID}.json").unlink(); (home / "elsewhere").write_text('{"error": "rate_limit"}')
    (d / f"{SID}.json").symlink_to(home / "elsewhere")
    assert agent.failure(SID, 0) is None


@pytest.mark.parametrize("kind", [failure.RATE_LIMITED, failure.NETWORK_ERROR])
def test_a_worker_whose_turn_ended_in_a_passing_failure_resumes_after_the_wait(multi, kind):
    """Its process lives on at an empty prompt: before, it waited there for ever."""
    clock = [1000.0]
    multi["ctl"].clock = lambda: clock[0]
    t = start(multi)
    fail(multi, "T1", kind)
    for _ in range(2):
        multi["ctl"].tick()
    assert len(launches(multi)) == 1 and "w-T1" in multi["w"].live          # not known to have ended: untouched
    multi["a"].ended = lambda session, since: {"error": "x"} if multi["a"].signals.get(session) else None
    multi["ctl"].tick()
    assert "w-T1" not in multi["w"].live and task(multi, "T1")["wait_until"] == clock[0] + COOLDOWN[kind]
    multi["ctl"].tick()
    assert len(launches(multi)) == 1
    clock[0] += COOLDOWN[kind] + 1
    multi["a"].signals.clear()
    for _ in range(3):
        multi["ctl"].tick()
    now = task(multi, "T1")
    assert len(launches(multi)) == 2 and now["crashes"] == 0 and now["waits"] == 1 and now["provider"] == "claude"
    assert (multi["p"].state / "worktrees/T1/T1-half.txt").read_text() == "unfinished" and now["session"] == t["session"]


def test_a_failure_that_never_passes_stops_after_a_few_waits(multi):
    clock = [1000.0]
    multi["ctl"].clock = lambda: clock[0]
    start(multi)
    multi["a"].failure = lambda session, since: failure.RATE_LIMITED
    multi["a"].ended = lambda session, since: {"error": "rate_limit"}
    for _ in range(40):
        multi["ctl"].tick(); clock[0] += 200
    assert len(launches(multi)) <= MAX_WAITS + 1 and "still failing" in task(multi, "T1")["attention"]


class Silent(dict):
    """A CTO that starts and answers nothing."""
    def __getitem__(self, name): return []


def silent(team, kind, die):
    team["script"], team["w"].script = team["w"].script, Silent()
    team["ctl"].tick(); team["ctl"].tick()
    session = team["s"].load()["roles"]["CTO"]
    team["ctl"].agent.failure = lambda sid, since: kind if sid == session else None
    if die:
        team["w"].die("CTO")


@pytest.mark.parametrize("kind,die,wait", [(failure.QUOTA_EXHAUSTED, False, 0), (failure.PROJECT_LIMIT, False, 0),
                                           (failure.NETWORK_ERROR, True, 400), (failure.RATE_LIMITED, False, 400)])
def test_a_consultation_stopped_by_the_provider_waits_instead_of_blocking_the_mission(team, kind, die, wait):
    clock = [1000.0]
    team["ctl"].clock = lambda: clock[0]
    silent(team, kind, die)
    clock[0] += 61                                                        # over stall_s
    for _ in range(6):
        team["ctl"].tick()
    m = mission.load(team["p"].state)
    assert m["phase"] == "SPEC" and not m.get("attempts") and kind in m["why"] and len(team["w"].prompts) == 1
    team["w"].script = team["script"]
    if wait:
        clock[0] += wait
    else:
        team["ctl"].reset_provider("claude")
    assert drive(team)["phase"] == "DONE"


def test_a_live_consultation_gets_time_to_retry(team):
    silent(team, failure.RATE_LIMITED, False)                              # the clock does not move
    for _ in range(3):
        team["ctl"].tick()
    assert mission.load(team["p"].state)["asked"] and not team["ctl"].down()


def test_a_consultation_that_just_dies_still_uses_up_its_attempts(team):
    silent(team, None, True)
    for _ in range(12):
        team["ctl"].tick()
        if "CTO" in team["w"].live and mission.load(team["p"].state).get("asked"):
            team["w"].die("CTO")
    assert mission.load(team["p"].state)["phase"] == "BLOCKED"


def test_credentials_are_not_kept_in_records(tmp_path):
    key = "-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----"
    kept = Records(tmp_path)
    ref = kept.evidence("T1", "verification", {"out": [f"token={FAKE}", key], "n": 1})
    kept.handoff("A", "B", "T1", "BLOCKED", blocking=f"it printed {FAKE}")
    text = (tmp_path / ref).read_text() + (tmp_path / "handoffs.jsonl").read_text()
    assert FAKE not in text and "MIIabc" not in text and text.count("[REDACTED]") == 3 and '"n": 1' in text
    assert quality.redact(f"x {FAKE} y") == "x [REDACTED] y" and quality.redact("sha " + "a" * 40) == "sha " + "a" * 40


def test_what_a_check_prints_reaches_nobody_with_a_credential_in_it(quality_env):
    contract = {"objective": "o", "criteria": [{"id": "C1", "text": "t", "check": {"run": "test -f calc.py"}}],
                "tdd": {"required": False, "exception": "x"}}
    leaky = NEW + f"\ndef test_leak():\n    print('sk-ant-' + 'oat01-' + {'Ab9_' * 12!r}); assert False\n"
    t = run(quality_env, {"calc.py": GOOD, "tests/test_new.py": leaky}, contract=contract)
    assert t["delivery"] != "VERIFIED" and FAKE not in json.dumps(t)
    assert not any(FAKE in f.read_text(errors="ignore") for f in quality_env["p"].state.rglob("*.json*"))


def test_a_commit_with_a_credential_is_refused_even_if_a_later_one_removes_it(quality_env):
    t = run(quality_env, {"calc.py": GOOD + f"\nTOKEN = '{FAKE}'\n", "tests/test_new.py": NEW})
    assert t["delivery"] != "VERIFIED" and "looks like a credential" in t["feedback"] and "calc.py" in t["feedback"]
    assert FAKE not in t["feedback"]


def test_leaks_reads_added_lines_only_and_is_not_fooled_by_the_text_of_a_file():
    patch = ("diff --git a/x b/x\n--- a/x\n+++ b/x\n@@ -1 +1,2 @@\n-" + FAKE + "\n+fine\n+++ b/other\n+" + FAKE + "\n"
             "diff --git a/y b/y\n--- a/y\n+++ b/y\n@@ -1 +0,0 @@\n-" + FAKE + "\n")
    assert quality.leaks(patch) == ["x"]


def test_research_is_planned_by_its_lead_and_building_by_the_pe(team):
    team["w"].script["spec.json"] = [SPEC]
    drive(team)
    assert "# Identity: PRINCIPAL_ENGINEER" in team["w"].prompts[1][2]
    m = {**mission.load(team["p"].state), "kind": "research", "phase": "PLAN"}
    prompt = mission._prompt(team["ctl"], m, "PE", "x")
    assert "# Identity: RESEARCH_LEAD" in prompt and "PRINCIPAL_ENGINEER" not in prompt and "as few as settle it" in prompt
    assert "RESEARCH_LEAD" not in team["w"].open_panes                      # on demand: no pane, no idle session
