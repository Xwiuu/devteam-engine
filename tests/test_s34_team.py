"""Who does what, and who takes over. Real git; runtime, processes and providers SIMULATED."""
import pytest
from dte import failure, providers, team
from test_controller import add, deliver, env, task  # noqa: F401 (fixture)
from test_failover import Fake, fail, launches, multi, start  # noqa: F401 (fixture)


def seats(roles):
    def of(role):
        return [{"provider": p, "model": m, "refused": r} for p, m, r in (roles.get(role) or [("claude", None, "")])]
    return of


@pytest.fixture
def crew(multi):  # noqa: F811
    multi["adapters"]["codex"] = Fake("codex", resume=True)
    multi["team"] = {}
    build = multi["make"]

    def make():
        ctl = build()
        ctl.adapters, ctl.team = multi["adapters"], seats(multi["team"])
        return ctl
    multi["make"], multi["ctl"] = make, make()
    return multi


@pytest.fixture
def state(tmp_path):
    (tmp_path / "p").mkdir()
    return tmp_path / "p"


# ---- the file
def test_team_is_saved_and_authorizes_what_it_names(state):
    assert team.load(state) == {} and team.seats(state, "QA") == []
    team.save(state, {"DEVELOPERS": {"provider": "agy", "model": "x-1", "fallback": [{"provider": "codex"}]}})
    assert team.seats(state, "DEVELOPERS") == [{"provider": "agy", "model": "x-1", "refused": ""}, {"provider": "codex", "model": None, "refused": ""}]
    assert team.seats(state, "CTO")[0]["provider"] == "claude"
    assert {n for n, c in providers.load(state).items() if c["authorized"]} == {"claude", "codex", "agy"}
    assert team.save(state, {"DEVOPS": {"provider": "kimi"}})["DEVOPS"]["provider"] == "kimi"


@pytest.mark.parametrize("role,entry,why", [
    ("BOSS", {"provider": "claude"}, "unknown role"), ("QA", {"provider": "gpt"}, "unknown provider"),
    ("DEVELOPERS", {"provider": "kimi"}, "interactive use only"), ("QA", {"provider": "ollama"}, "serves models"),
    ("QA", {"provider": "codex", "model": "--yolo"}, "not a model"), ("QA", {"provider": "codex", "fallback": [{"provider": "codex"}]}, "twice"),
    ("CTO", {"provider": "claude", "fallback": [{"provider": "kimi"}]}, "interactive use only")])
def test_a_wrong_team_is_refused_whole(state, role, entry, why):
    with pytest.raises(team.Wrong, match=why):
        team.save(state, {"QA": {"provider": "codex"}, role: entry})
    assert team.load(state) == {} and not providers.load(state)["codex"]["authorized"]


def test_isolation_is_never_lowered_by_a_substitute_unless_accepted(state):
    entry = {"provider": "claude", "fallback": [{"provider": "codex"}]}
    team.save(state, {"CTO": entry})
    assert "accept-exposed-login" in team.seats(state, "CTO")[1]["refused"]
    entry["fallback"][0]["accepted"] = True
    team.save(state, {"CTO": entry})
    assert team.seats(state, "CTO")[1]["refused"] == ""
    team.save(state, {"QA": {"provider": "codex", "fallback": [{"provider": "claude"}]}})
    assert team.seats(state, "QA")[1]["refused"] == ""                          # stronger is fine


def test_presets_are_shared_and_do_not_carry_an_accepted_risk(state, tmp_path):
    other = tmp_path / "b"
    other.mkdir()
    for name in team.BUILTIN:
        team.apply(state, name)
    assert team.load(state)["CTO"]["model"] == "opus" and team.load(state)["DEVELOPERS"]["fallback"][0]["provider"] == "codex"
    team.save(state, {"CTO": {"provider": "claude", "fallback": [{"provider": "codex", "accepted": True}]}})
    team.keep(state, "mine")
    team.apply(other, "mine")
    assert team.load(other)["CTO"]["fallback"] == [{"provider": "codex", "model": None, "accepted": False}]
    with pytest.raises(team.Wrong):
        team.keep(state, "claude")


# ---- developers
def test_developers_use_only_the_teams_providers_in_its_order(crew):
    crew["team"]["DEVELOPERS"] = [("codex", "big", ""), ("claude", None, "")]
    add(crew, "T1")
    crew["ctl"].tick()
    assert task(crew, "T1")["provider"] == "codex" and task(crew, "T1")["model"] == "big"
    fail(crew, "T1", failure.QUOTA_EXHAUSTED)
    crew["ctl"].tick()
    assert task(crew, "T1")["provider"] == "claude" and not task(crew, "T1")["model"]     # kilo is authorized and ranked, but not in the team
    fail(crew, "T1", failure.AUTH_REQUIRED)
    crew["ctl"].tick()
    assert "no provider to fail over to" in task(crew, "T1")["attention"] and len(launches(crew)) == 2


def test_a_refused_substitute_is_not_used_and_the_reason_is_said(crew):
    crew["team"]["DEVELOPERS"] = [("claude", None, ""), ("codex", None, "its login is visible")]
    start(crew)
    fail(crew, "T1", failure.QUOTA_EXHAUSTED)
    crew["ctl"].tick()
    assert task(crew, "T1")["provider"] == "claude" and "its login is visible" in task(crew, "T1")["attention"] and len(launches(crew)) == 1


def test_context_limit_moves_on_without_blaming_the_provider(crew):
    crew["team"]["DEVELOPERS"] = [("claude", None, ""), ("codex", None, "")]
    before = start(crew)
    fail(crew, "T1", failure.CONTEXT_EXHAUSTED)
    crew["ctl"].tick()
    after = task(crew, "T1")
    assert after["provider"] == "codex" and not crew["s"].load().get("down") and after["branch"] == before["branch"]
    assert (crew["p"].state / "worktrees/T1/T1-half.txt").read_text() == "unfinished"


def test_context_limit_without_a_substitute_starts_a_fresh_conversation(crew):
    crew["team"]["DEVELOPERS"] = [("claude", None, "")]
    before = start(crew)
    fail(crew, "T1", failure.CONTEXT_EXHAUSTED, die=True)
    crew["ctl"].tick()
    after = task(crew, "T1")
    assert after["provider"] == "claude" and after["session"] != before["session"] and launches(crew)[-1][1] == "new"


def test_a_worker_that_keeps_dying_goes_to_the_substitute(crew):
    crew["team"]["DEVELOPERS"] = [("claude", None, ""), ("codex", None, "")]
    start(crew)
    for _ in range(3):
        crew["w"].die("w-T1")
        crew["ctl"].tick()
    assert task(crew, "T1")["provider"] == "codex" and not crew["s"].load().get("down")


def test_no_substitute_beside_a_process_that_will_not_die(crew):
    crew["team"]["DEVELOPERS"] = [("claude", None, ""), ("codex", None, "")]
    start(crew)
    crew["w"].stubborn.add("w-T1")
    fail(crew, "T1", failure.CONTEXT_EXHAUSTED)
    crew["ctl"].tick()
    crew["ctl"].tick()
    assert len(launches(crew)) == 1 and "will not die" in task(crew, "T1")["attention"]


# ---- the reviewer
def reviews(e):
    return [a for n, a in e["w"].launched if n == "PE" and a[1] == "review"]


def delivered(e):
    e["w"].verdicts = []                                    # it is asked and has not answered
    add(e, "T1")
    e["ctl"].tick()
    deliver(e, "T1")
    e["ctl"].tick()


def test_the_reviewer_is_the_teams_and_a_substitute_takes_over(crew):
    crew["team"]["REVIEWER"] = [("codex", "r1", ""), ("claude", None, "")]
    delivered(crew)
    first = crew["s"].load()["roles"]["PE"]
    assert reviews(crew)[-1][0] == "codex" and crew["s"].load()["seats"][first] == {"role": "REVIEWER", "provider": "codex", "model": "r1"}
    crew["adapters"]["codex"].signals[first] = failure.QUOTA_EXHAUSTED
    crew["ctl"].tick()
    crew["ctl"].tick()
    assert reviews(crew)[-1][0] == "claude" and crew["s"].load()["down"]["codex"]["class"] == failure.QUOTA_EXHAUSTED
    assert task(crew, "T1")["review"] == "PENDING" and "REVIEWER: codex -> claude" in (crew["p"].state / "events.jsonl").read_text()


def test_a_reviewer_that_leaves_without_a_verdict_is_replaced_by_the_substitute(crew):
    crew["team"]["REVIEWER"] = [("codex", None, ""), ("claude", None, "")]
    delivered(crew)
    crew["w"].die("PE")
    crew["ctl"].tick()
    crew["ctl"].tick()
    assert [a[0] for a in reviews(crew)] == ["codex", "claude"]


def test_without_anybody_to_review_the_delivery_is_kept_and_blocked(crew):
    crew["team"]["REVIEWER"] = [("codex", None, "")]
    delivered(crew)
    crew["adapters"]["codex"].signals[crew["s"].load()["roles"]["PE"]] = failure.AUTH_REQUIRED
    crew["ctl"].tick()
    assert task(crew, "T1")["review"] == "BLOCKED" and "codex: marked down: AUTH_REQUIRED" in task(crew, "T1")["attention"]


# ---- permanent panes
def test_permanent_panes_are_started_with_their_own_provider_and_model(crew):
    crew["team"].update(QA=[("codex", "q1", "")], RELEASE=[("kilo", None, ""), ("claude", None, "")])
    crew["adapters"]["kilo"].capabilities = frozenset()
    crew["ctl"].tick()
    first = {n: a for n, a in reversed(crew["w"].launched)}
    assert first["QA"][0] == "codex" and first["RELEASE"][0] == "claude" and first["CTO"][0] == "claude"
    data = crew["s"].load()
    assert data["seats"][data["roles"]["QA"]]["model"] == "q1"


# ---- from the correctness review of 3.1
def test_a_team_that_is_gone_leaves_nobody_authorized_and_the_owners_own_word_stays(tmp_path):
    state = tmp_path / "p"; state.mkdir()
    on = lambda: {n for n, c in providers.load(state).items() if c["authorized"]}
    providers.save(state, "opencode", authorized=True)
    team.apply(state, "multi-provider")
    assert on() == {"claude", "opencode", "agy", "codex", "kimi"}
    team.save(state, {"DEVOPS": {"provider": "claude"}})
    assert "kimi" not in on()                                   # no role names it any more
    team.directly(state, "codex")                               # `dte provider enable codex`
    team.clear(state)
    assert on() == {"claude", "opencode", "codex"}


@pytest.mark.parametrize("files,package,found", [
    (["package.json", "src/a.spec.js"], "", True), (["package.json", "__tests__/a.tsx"], "", True), (["package.json"], '{"scripts": {"test": "jest"}}', True),
    (["package.json"], '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}', False), (["package.json", "app.js"], '{"scripts": {"test": "node --test"}}', False),
    (["package.json", "node_modules/x/test/a.js"], "{", False), (["package.json", "src/latest.js", "contest.js"], "", False)])
def test_tests_the_profile_does_not_know_are_not_taken_for_none(files, package, found):
    from dte import profiles
    assert bool(profiles.unclaimed(profiles.BUILTIN["node"], files, package)) == found


@pytest.mark.parametrize("text,kind", [
    ("thread panicked at src/exec.rs:401:9", "UNKNOWN"), ("listening on 127.0.0.1:4290, read 429 bytes, 503 files", "UNKNOWN"),
    ("unexpected status 401", "AUTH_REQUIRED"), ("HTTP/1.1 429", "RATE_LIMITED"), ("error code: 503", "PROVIDER_UNAVAILABLE"), ("model foo-9 not found", "PROVIDER_UNAVAILABLE")])
def test_a_number_in_a_log_is_not_a_status(text, kind):
    from dte import failure
    assert failure.classify_text("", None, text) == kind


def test_a_role_pane_of_a_team_that_is_gone_returns_to_claude(multi):
    w, ctl = multi["w"], multi["ctl"]
    ctl.store.meta(roles={"QA": "s1"}, seats={"s1": {"role": "QA", "provider": "codex", "model": None}, "s2": {"role": "CTO", "provider": "codex", "model": None}})
    started = []
    ctl.team, ctl.launch = lambda role: [], lambda role, row, argv, cwd, *a: started.append(role)
    ctl.store.meta(roles={r: ("s1" if r == "QA" else f"n-{r}") for r in ("CTO", "PE", "DEVOPS", "QA", "SECURITY", "RELEASE")})
    ctl.permanent()
    assert "QA" in started and set(ctl.store.load()["seats"]) == {"s2"} and ctl.provider_of("s1") == "claude"


def test_research_on_a_project_without_tests_stops_before_anybody_is_paid(monkeypatch):
    from types import SimpleNamespace
    from dte import mission
    said = []
    monkeypatch.setattr(mission, "_foundation", lambda *a: "no tests yet")
    monkeypatch.setattr(mission.profiles, "load", lambda state: {"name": "python"})
    monkeypatch.setattr(mission, "_block", lambda ctl, m, why: said.append(why))
    m = {"id": "M1", "kind": "research", "base": "x"}
    assert mission.research.applies(m) and not mission._baseline(SimpleNamespace(p=SimpleNamespace(state="")), m)
    assert "no tests yet" in said[0] and not m.get("baseline")


def test_idle_panes_of_a_team_open_while_its_provider_is_paused(crew):
    crew["team"]["CTO"] = [("claude", "opus", "")]
    ctl = crew["make"]()
    ctl.mark_down("claude", failure.PROJECT_LIMIT)
    started = []
    ctl.launch = lambda role, row, argv, cwd, *a: started.append(role)
    ctl.permanent()
    assert "CTO" in started and ctl.store.load()["failing_roles"] == [] and ctl.staff("CTO")[0] is None      # open, and still asked nothing
