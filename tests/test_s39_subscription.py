"""Only what the owner's plans already pay for: who is signed in and how, what is left, what is refused, and what happens at a limit. The CLIs
here are stand-ins that answer as the real ones did on 2 January 2027; no model and no account is used."""
import argparse, http.client, json, os, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import pytest
from dte import broker, cli, detect, failure, mission, policy, profiles, providers, setup, subscription, team
from dte.gitio import git
from dte.project import Project
from test_controller import add, env, task  # noqa: F401 (fixture)
from test_core import make_repo
from test_failover import fail, launches, multi, start  # noqa: F401 (fixture)
from test_s09r1_network import ask as post
from test_s11_mission import SPEC, drive, step, team as crew  # noqa: F401 (fixture)

OAT = "sk-ant-oat01-" + "FAKE" * 20
SECRET = "SECRET-IN-A-FILE"
LIMITS = {"limitId": "codex", "planType": "plus", "credits": {"hasCredits": False, "unlimited": False, "balance": "0"}, "spendControlReached": False,
          "primary": {"usedPercent": 16, "windowDurationMins": 300, "resetsAt": 4102444800}, "secondary": {"usedPercent": 12, "windowDurationMins": 10080, "resetsAt": 4102444900}}
CHATGPT = {"type": "chatgpt", "email": "person@example.com", "planType": "plus"}


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """A HOME and a PATH of its own: `has(name, script)` installs a stand-in."""
    for k, v in {"HOME": tmp_path / "home", "XDG_STATE_HOME": tmp_path / "state", "XDG_RUNTIME_DIR": tmp_path / "run", "PATH": f"{tmp_path}/bin:/usr/bin:/bin",
                 "GIT_CONFIG_GLOBAL": "/dev/null"}.items():
        monkeypatch.setenv(k, str(v))
    for k in ("DTE_CLAUDE_TOKEN_FILE", "DTE_CLAUDE_BIN", "DTE_UNIT", "CODEX_HOME"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "home").mkdir(); (tmp_path / "bin").mkdir()
    def has(name, script):
        (tmp_path / "bin" / name).write_text(script); (tmp_path / "bin" / name).chmod(0o755)
    has.root = tmp_path
    return has


def codex(has, account=CHATGPT, limits=LIMITS, ordinary=True):
    """Signed in, with the answers of `codex app-server`."""
    (has.root / "home/.codex").mkdir(exist_ok=True)
    (has.root / "home/.codex/auth.json").write_text(json.dumps({"tokens": {"access_token": SECRET}}))
    kind = "ChatGPT" if (account or {}).get("type") == "chatgpt" else "an API key"
    has("codex", f"""#!/usr/bin/python3
import json, os, socket, sys
if sys.argv[1:] == ["login", "status"]:
    print("Logged in using {kind}"); sys.exit()
assert sys.argv[1:] == ["app-server"] and not [k for k in os.environ if k.startswith(("OPENAI_", "CODEX_")) and k != "CODEX_HOME"]
assert socket.gethostbyname("auth.openai.com") == "127.0.0.1"           # a sign-in cannot be renewed, and so cannot be lost, by looking
try:
    open(os.environ["CODEX_HOME"] + "/auth.json", "a"); sys.exit("the login file can be written")
except OSError:
    pass
answers = {{1: {{}}, 2: {{"account": json.loads('''{json.dumps(account)}''')}}, 3: {{"ordinaryUsageAllowed": {ordinary}, "rateLimits": json.loads('''{json.dumps(limits)}''')}}}}
for line in sys.stdin:
    asked = json.loads(line)
    if "id" in asked:
        print(json.dumps({{"method": "noise"}})); print(json.dumps({{"id": asked["id"], "result": answers[asked["id"]]}}), flush=True)
""")


def agy(has, groups):
    has("agy", f"""#!/usr/bin/python3
import json, sys
if sys.argv[1:3] == ["login", "--status"]:
    print("person@example.com")
elif sys.argv[1] == "models":
    print("gemini-4-neon\\tGemini 4 Neon")
else:
    print(json.dumps({{"command": {{"data": {{"groups": {groups!r}}}}}}}))
""")


def claude(has, **said):
    told = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "subscriptionType": "pro", "email": "person@example.com", "orgId": "ORG", **said}
    has("claude", f"#!/usr/bin/python3\nprint('''{json.dumps(told)}''')\n")


# ---- which account
def test_a_plan_is_told_from_an_api_account(computer):
    claude(computer); assert subscription._claude()["kind"] == "subscription" and subscription._claude()["plan"] == "pro"
    claude(computer, apiKeySource="ANTHROPIC_API_KEY"); assert subscription._claude()["kind"] == "api"
    claude(computer, apiProvider="bedrock"); assert subscription._claude()["kind"] == "api"
    claude(computer, loggedIn=False); assert not subscription._claude()["signed"]
    codex(computer); assert subscription._codex()["kind"] == "subscription"
    codex(computer, {"type": "apiKey"}); assert subscription._codex()["kind"] == "api"


def test_what_the_owner_exported_is_given_to_none_of_the_probes(computer, monkeypatch):
    for k in ("OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_GEMINI_BASE_URL"):
        monkeypatch.setenv(k, SECRET)
    codex(computer)                                                      # the stand-in fails when it sees one
    assert subscription.quota("codex")["ok"] and not any(v == SECRET for v in subscription._env().values())


def test_kimi_opencode_and_kilo_are_recognised_without_reading_a_key_aloud(computer):
    home = computer.root / "home"
    (home / ".kimi-code/credentials").mkdir(parents=True); (home / ".kimi-code/credentials/a.json").write_text(SECRET)
    (home / ".kimi-code/config.toml").write_text('[providers."managed:kimi-code"]\napi_key = ""\n[providers."managed:kimi-code".oauth]\nkey = "x"\n[models."kimi-code/k3.1-pro"]\na = 1\n')
    (home / ".local/share/opencode").mkdir(parents=True)
    (home / ".local/share/opencode/auth.json").write_text(json.dumps({"groq": {"type": "api", "key": SECRET}}))
    assert subscription._kimi()["kind"] == "subscription" and subscription.models("kimi") == ["kimi-code/k3.1-pro"]
    found = subscription._opencode()
    assert found["kind"] == "api" and "groq (API key)" in found["why"] and SECRET not in json.dumps(found)
    for name in ("opencode", "kilo"):
        assert subscription.refusal(name)


# ---- how much is left
def test_codex_says_what_is_left_and_when_it_renews(computer):
    codex(computer)
    q = subscription.quota("codex")
    assert q["ok"] and q["plan"] == "plus" and [(w["name"], w["used_percent"]) for w in q["windows"]] == [("5h", 16.0), ("weekly", 12.0)]
    kept = "".join(f.read_text() for f in (computer.root / "state/dte").glob("*.json"))
    assert SECRET not in kept and "person@example.com" not in kept and not subscription.refusal("codex")


@pytest.mark.parametrize("why,change", [
    ("credits", {"limits": {**LIMITS, "credits": {"hasCredits": True, "unlimited": False}}}), ("credits", {"limits": {**LIMITS, "credits": None}}),
    ("API key", {"account": {"type": "apiKey"}}), ("did not say", {"account": None}), ("did not say", {"limits": None}),
    ("limit of the plan is reached", {"ordinary": False}), ("limit of the plan is reached", {"limits": {**LIMITS, "spendControlReached": True}}),
    ("99% of its weekly limit", {"limits": {**LIMITS, "secondary": {**LIMITS["secondary"], "usedPercent": 99}}})])
def test_codex_is_refused_unless_only_its_plan_can_be_used(computer, why, change):
    codex(computer, **change)
    repo = make_repo(computer.root / "r"); p = Project.init(repo)
    there, said = providers.adapter("codex", None, p.state).availability()
    assert not there and why in said, said
    policy.set_value(p.state, "subscription_only", "off")                 # only the owner lifts this, by name
    assert providers.adapter("codex", None, p.state).availability()[0]


def bucket(name, left): return {"id": name, "window": "x", "remaining_fraction": left, "reset_time": "2099-01-01T00:00:00Z"}


def test_nobody_is_sent_to_sign_in_where_it_would_not_help(computer):
    p = Project.init(make_repo(computer.root / "r"))
    for name in ("kilo", "opencode"):
        computer(name, "#!/bin/sh\necho 1.0\n")
        assert providers.adapter(name, None, p.state).availability() == (False, subscription.NEVER[name])


def test_antigravity_shows_its_limits_or_is_refused(computer):
    agy(computer, [{"name": "Gemini", "buckets": [bucket("gemini-weekly", 0.9), bucket("gemini-5h", 0.0)]}, {"name": "3p", "buckets": [bucket("3p-5h", 1)]}])
    q = subscription._agy_quota()
    assert q["ok"] and [w["used_percent"] for w in q["windows"]] == [10.0, 100.0, 0.0] and q["windows"][0]["resets_at"] > time.time()
    assert subscription.full(q["windows"])["name"] == "gemini 5h" and subscription.full(q["windows"], "claude-opus-5-5") is None
    agy(computer, [])
    assert not subscription._agy_quota()["ok"] and subscription.models("agy") == ["gemini-4-neon"]


# ---- Claude: request by request
class Upstream(BaseHTTPRequestHandler):
    told, seen = {}, []
    def do_POST(self):
        self.seen.append(json.loads(self.rfile.read(int(self.headers["content-length"])))); self.send_response(200)
        for k, v in {**self.told, "content-type": "application/json", "content-length": "11"}.items():
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(b'{"ok":true}')
    log_message = lambda *a: None


@pytest.fixture
def api(tmp_path):
    Upstream.seen, Upstream.told = [], {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token, made = tmp_path / "token", []
    def make(kind=OAT, **limits):
        token.write_text(kind); token.chmod(0o600)
        made.append(broker.Broker(tmp_path / f"api{len(made)}.sock", token, lambda: http.client.HTTPConnection(*server.server_address), ledger=tmp_path / "api-usage.json",
                                  limits={"plan": True, **limits}))
        return tmp_path / f"api{len(made) - 1}.sock"
    yield make
    for b in made:
        b.close()
    server.shutdown()


def test_an_api_key_never_reaches_the_api_in_this_mode(api):
    status, said = post(api("sk-ant-api03-" + "x" * 90))
    assert status == 401 and b"not one of a Claude plan" in said and not Upstream.seen
    assert post(api("sk-ant-api03-" + "x" * 90, plan=False))[0] == 200


@pytest.mark.parametrize("body,beta", [({"model": "claude-opus-5-6", "speed": "fast"}, ""), ({"model": "claude-fable-5-1"}, ""), ({"model": "claude-sonnet-4-6"}, "context-1m-2025-08-07")])
def test_what_is_billed_apart_even_below_the_limit_is_refused(api, body, beta):
    status, said = post(api(), body={"messages": [], **body}, headers={"anthropic-beta": beta})
    assert status == 403 and b"extra usage" in said and not Upstream.seen


U = "anthropic-ratelimit-unified-"


@pytest.mark.parametrize("headers", [{U + "5h-utilization": "0.99", U + "5h-reset": "4102444800"}, {U + "7d-utilization": "1.02"}, {U + "status": "rejected", U + "reset": "4102444800"},
                                     {U + "overage-in-use": "true"}, {U + "representative-claim": "overage"}])
def test_nothing_is_asked_once_the_plan_is_used_up_not_even_after_a_restart(api, headers):
    Upstream.told = headers
    way = api()
    assert post(way)[0] == 200
    for again in (way, api()):                                            # the second one is a new controller
        status, said = post(again)
        assert status == 403 and broker.PLAN_LIMIT.removeprefix("dte: ").encode() in said and len(Upstream.seen) == 1


def test_below_the_limit_and_after_the_renewal_work_goes_on(api):
    Upstream.told = {U + "5h-utilization": "0.99", U + "5h-reset": str(time.time() + 1), U + "7d-utilization": "0.5", U + "overage-status": "allowed"}
    way = api()
    assert post(way)[0] == 200 and post(way)[0] == 403
    time.sleep(1.2)
    Upstream.told = {U + "5h-utilization": "0.01"}
    assert post(way)[0] == 200 and post(way)[0] == 200


def test_extra_usage_stops_everything_even_when_the_window_of_one_model_is_what_is_full(api):
    Upstream.told = {U + "7d_opus-utilization": "1.0", U + "7d_opus-reset": "4102444800", U + "overage-in-use": "true", U + "5h-utilization": "0.2"}
    way = api()
    assert [post(way)[0] for _ in range(3)] == [200, 403, 403] and len(Upstream.seen) == 1


def test_what_an_account_was_told_does_not_stop_another_one(api, tmp_path):
    Upstream.told = {U + "7d-utilization": "0.99", U + "7d-reset": "4102444800"}
    way = api()
    assert post(way)[0] == 200 and post(way)[0] == 403
    (tmp_path / "token").write_text("sk-ant-oat01-" + "OTHER" * 16)
    Upstream.told = {U + "7d-utilization": "0.1"}
    assert post(way)[0] == 200 and post(api("sk-ant-oat01-" + "OTHER" * 16))[0] == 200
    assert "OTHER" not in (tmp_path / "api-limits.json").read_text()


def test_a_full_window_that_does_not_say_until_when_is_asked_again_after_five_hours():
    assert broker.windows({U + "representative-claim": "overage"}, 1000)[0]["resets_at"] == 1000 + 5 * 3600
    assert broker.windows({U + "overage-in-use": "true", U + "7d-utilization": "1", U + "7d-reset": "9000"}, 1000)[-1]["resets_at"] == 9000
    assert broker.windows({U + "overage-in-use": "true", U + "5h-utilization": "1", U + "5h-reset": "4000", U + "7d-utilization": "0.3", U + "7d-reset": "9000"}, 1000)[-1]["resets_at"] == 4000


def test_the_refusal_is_known_as_a_used_up_plan():
    text = f"API Error: 403 {{\"error\":{{\"message\":\"{broker.PLAN_LIMIT}\"}}}}"
    assert failure.classify({"error": "unknown", "status": 403, "text": text}) == failure.QUOTA_EXHAUSTED


# ---- at a limit: a substitute, or a pause until the renewal
def test_at_the_limit_a_substitute_takes_over(multi, monkeypatch):
    until = multi["ctl"].clock() + 5000
    monkeypatch.setattr(subscription, "renews", lambda *a, **k: until)
    start(multi); fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick()
    assert task(multi, "T1")["provider"] == "kilo" and multi["s"].load()["down"]["claude"]["until"] == until + 60


@pytest.mark.parametrize("die", [True, False])
def test_without_a_substitute_the_work_waits_for_the_renewal_and_goes_on_by_itself(multi, monkeypatch, die):
    now = [multi["ctl"].clock()]
    multi["ctl"].clock = lambda: now[0]
    until = now[0] + 5000
    monkeypatch.setattr(subscription, "renews", lambda *a, **k: until if now[0] < until else None)
    for name in ("codex", "kilo"):
        multi["config"][name]["authorized"] = False
    before = start(multi); fail(multi, "T1", failure.QUOTA_EXHAUSTED, die=die); multi["ctl"].tick()
    t = task(multi, "T1")
    assert t["wait_until"] == until + 60 and t["task"] == "RUNNING" and (multi["p"].state / "worktrees/T1/T1-half.txt").read_text() == "unfinished"
    now[0] += 4000; multi["ctl"].tick(); multi["ctl"].tick()
    assert len(launches(multi)) == 1, "nothing is asked of a plan that is used up"
    now[0] += 1100; multi["adapters"]["claude"].signals.clear(); multi["ctl"].tick(); multi["ctl"].tick()
    after = task(multi, "T1")
    assert len(launches(multi)) == 2 and after["provider"] == "claude" and after["worktree"] == before["worktree"] and after["crashes"] == 0 and not multi["ctl"].down()


def alone(multi, *others):
    now = [multi["ctl"].clock()]
    multi["ctl"].clock = lambda: now[0]
    for name in others:
        multi["config"][name]["authorized"] = False
    return now


def test_a_renewal_that_becomes_known_later_ends_the_pause_too(multi, monkeypatch):
    now, said = alone(multi, "codex", "kilo"), [None]
    monkeypatch.setattr(subscription, "renews", lambda *a, **k: said[0])
    start(multi); fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick()
    assert multi["s"].load()["down"]["claude"]["until"] is None and "w-T1" in multi["w"].live
    said[0] = now[0] + 500
    multi["ctl"].tick(); multi["ctl"].tick()
    assert task(multi, "T1")["wait_until"] == said[0] + 60 and "w-T1" not in multi["w"].live
    now[0] += 600; multi["adapters"]["claude"].signals.clear(); multi["ctl"].tick(); multi["ctl"].tick()
    assert len(launches(multi)) == 2


def test_a_provider_that_never_said_when_is_back_once_it_says_there_is_room(multi, monkeypatch):
    alone(multi, "claude", "kilo")
    multi["config"]["claude"]["authorized"] = False
    said = [{"ok": False, "why": "codex did not say", "windows": [], "at": 0}]
    monkeypatch.setattr(subscription, "quota", lambda name, *a, **k: said[0] if name == "codex" else {})
    start(multi); assert task(multi, "T1")["provider"] == "codex"
    fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick(); multi["ctl"].tick()
    said[0] = {"ok": True, "why": "", "windows": [{"name": "5h", "used_percent": 3, "resets_at": None}], "at": time.time()}
    multi["ctl"].tick()
    assert multi["ctl"].down(), "a reading of the same minute may be older than the limit"
    said[0] = {**said[0], "at": time.time() + 900}
    multi["adapters"]["codex"].signals.clear(); multi["ctl"].tick()
    assert not multi["ctl"].down()


def test_another_claude_login_ends_the_pause_of_the_first(multi, monkeypatch, tmp_path):
    now, token = alone(multi, "codex", "kilo"), tmp_path / "other-token"
    token.write_text(OAT); token.chmod(0o600)
    monkeypatch.setenv("DTE_CLAUDE_TOKEN_FILE", str(token))
    monkeypatch.setattr(subscription, "renews", lambda *a, **k: now[0] + 6 * 86400)
    start(multi); fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick()
    assert multi["ctl"].down()
    token.write_text("sk-ant-oat01-" + "OTHER" * 16); multi["adapters"]["claude"].signals.clear(); multi["ctl"].tick(); multi["ctl"].tick()
    assert not multi["ctl"].down() and len(launches(multi)) == 2


def test_replacing_an_agent_whose_provider_may_not_begin_uses_the_substitute(multi, monkeypatch):
    alone(multi, "kilo")
    start(multi); multi["s"].update("T1", replace=True)
    monkeypatch.setattr(multi["adapters"]["claude"], "availability", lambda model=None: (False, "near its limit"), raising=False)
    multi["ctl"].tick()
    assert task(multi, "T1")["provider"] == "codex" and not task(multi, "T1")["replace"] and len(launches(multi)) == 2


def test_a_substitute_that_comes_back_ends_the_pause(multi, monkeypatch):
    now = alone(multi, "kilo")
    monkeypatch.setattr(subscription, "renews", lambda *a, **k: now[0] + 6 * 86400)
    start(multi); multi["ctl"].mark_down("codex", failure.RATE_LIMITED)
    fail(multi, "T1", failure.QUOTA_EXHAUSTED); multi["ctl"].tick()
    assert task(multi, "T1")["provider"] == "claude" and task(multi, "T1")["wait_until"]
    now[0] += 400; multi["ctl"].tick(); multi["ctl"].tick()
    assert task(multi, "T1")["provider"] == "codex" and not task(multi, "T1")["wait_until"]


def test_a_task_does_not_go_on_with_a_provider_that_may_not_begin_work_now(multi, monkeypatch):
    alone(multi, "codex", "kilo")
    may = [(False, "this ChatGPT account has credits")]
    start(multi)
    monkeypatch.setattr(multi["adapters"]["claude"], "availability", lambda model=None: may[0], raising=False)
    multi["w"].die("w-T1"); multi["ctl"].tick(); multi["ctl"].tick()
    assert len(launches(multi)) == 1 and "has credits" in task(multi, "T1")["attention"] and not multi["ctl"].down()
    may[0] = (True, ""); multi["ctl"].tick()
    assert len(launches(multi)) == 2


def test_a_limit_just_reached_is_read_again_and_waited_for_no_longer_than_needed(computer, monkeypatch):
    p, now = Project.init(make_repo(computer.root / "r")), time.time()
    codex(computer)
    assert subscription.quota("codex", p.state)["windows"][0]["used_percent"] == 16
    codex(computer, limits={**LIMITS, "primary": {**LIMITS["primary"], "usedPercent": 100}}, ordinary=False)
    assert subscription.renews("codex", p.state) is None and subscription.renews("codex", p.state, fresh=True) == 4102444800
    said = [{"name": "5h", "used_percent": 99, "resets_at": now + 3600}, {"name": "weekly", "used_percent": 96, "resets_at": now + 6 * 86400}]
    monkeypatch.setattr(subscription, "quota", lambda *a, **k: {"windows": said})
    assert subscription.renews("claude") == now + 3600                       # it works until 98%
    said[:] = [{"name": "gemini-5h", "used_percent": 100, "resets_at": now + 60}, {"name": "3p-5h", "used_percent": 100, "resets_at": now + 900}]
    assert subscription.renews("agy", model="gemini-4-neon") == now + 60 and subscription.renews("agy", model="claude-sonnet-5") == now + 900


def test_the_model_of_the_role_decides_which_limit_counts(computer, monkeypatch):
    agy(computer, [{"name": "Gemini", "buckets": [bucket("gemini-5h", 0.9)]}, {"name": "3p", "buckets": [bucket("3p-5h", 0.0)]}])
    p = Project.init(make_repo(computer.root / "r"))
    monkeypatch.setattr(providers, "login", lambda *a: True)
    monkeypatch.setattr(setup, "boxed", lambda own, home, command: command)
    one = providers.adapter("agy", None, p.state)
    assert one.availability()[0] and not one.availability("claude-sonnet-5")[0]


# ---- the team
def states(**k): return {**{n: "Not installed" for n in providers.SPECS}, **k}


def test_the_proposal_uses_what_is_there_and_not_claude_for_everything():
    everything = team.propose(states(claude="Ready", codex="Ready", agy="Login required", kimi="Login required"), {"agy", "kimi"})
    assert {r: e["provider"] for r, e in everything.items()} == {"CTO": "claude", "PRINCIPAL_ENGINEER": "claude", "REVIEWER": "codex", "DEVELOPERS": "agy", "DEVOPS": "kimi", "QA": "codex",
                                                                 "SECURITY": "agy", "RELEASE": "codex", "RESEARCH_LEAD": "claude"}
    assert everything["CTO"]["model"] == "opus" and everything["PRINCIPAL_ENGINEER"]["model"] == "sonnet" and [f["provider"] for f in everything["DEVELOPERS"]["fallback"]] == ["codex"]
    for known in (states(claude="Ready"), states(codex="Ready", kilo="Unavailable"), states(claude="Ready", kimi="Restricted", codex="Unavailable")):
        made = team.propose(known)
        for role, entry in made.items():
            team.check(role, entry)
            assert all(known[s["provider"]] in ("Ready", "Restricted") for s in (entry, *entry["fallback"]))
    assert team.propose(states(kimi="Restricted")) == {} == team.propose(states())


def test_kimi_is_never_given_work_that_nobody_watches(tmp_path):
    for role in team.WORKING:
        with pytest.raises(team.Wrong, match="interactive use only"):
            team.check(role, {"provider": "kimi"})
    assert team.check("DEVOPS", {"provider": "kimi"}) and not any("kimi" in w for r in team.WORKING for w in team.WISHES[r])


def test_a_team_is_chosen_whole_kept_as_the_default_and_used_by_the_next_project(computer):
    a, b = (Project.init(make_repo(computer.root / n)) for n in "ab")
    chosen = {**team.propose(states(claude="Ready", codex="Ready")), "DEVELOPERS": {"provider": "claude", "model": "haiku", "fallback": [{"provider": "codex", "accepted": True}]}}
    with pytest.raises(team.Wrong, match="names every role"):
        team.use(a.state, {"CTO": chosen["CTO"]})
    with pytest.raises(team.Wrong):
        team.use(a.state, {**chosen, "CTO": {"provider": "kimi"}})
    assert not team.load(a.state) and not team.default(a.state), "all of it or nothing"
    team.use(a.state, chosen)
    assert not team.adopt(b.state) and not team.load(b.state), "not the default yet"
    team.use(a.state, chosen, always=True)
    assert team.adopt(b.state) and team.load(b.state) == team.load(a.state) and not team.adopt(b.state)
    assert not team.seats(b.state, "DEVELOPERS")[1]["refused"] and providers.load(b.state)["codex"]["authorized"]
    (b.state.parent / "default-team.json").write_text("{")
    assert team.default(b.state) == {}


def test_the_default_team_does_not_come_over_what_the_owner_refused_here(computer):
    a, b, c = (Project.init(make_repo(computer.root / n)) for n in "abc")
    team.use(a.state, {**{r: {"provider": "claude"} for r in team.ROLES}, "QA": {"provider": "codex"}}, always=True)
    providers.save(b.state, "codex", authorized=False); team.directly(b.state, "codex", False)
    assert team.unwelcome(b.state) == ["codex"] and not team.adopt(b.state) and not providers.load(b.state)["codex"]["authorized"]
    policy.trust(b.state, b.repo, False)
    with pytest.raises(cli.Stop, match="default team uses codex, disabled in this project"):
        cli.cmd_run(b, argparse.Namespace(text="x", cmd="run", mode="auto", max_workers=None, model=None, no_start=True))
    providers.save(b.state, "codex", authorized=True); team.directly(b.state, "codex")
    assert team.adopt(b.state)
    old = Project.init(make_repo(computer.root / "old"))
    providers.save(old.state, "codex", authorized=False)                       # by 3.1.0rc3, which kept no list
    (old.state / "settings.json").write_text("{}")
    assert team.unwelcome(old.state) == ["codex"] and next(s for s in setup.steps(old.repo)[1] if s["id"] == "team")["state"] == setup.TODO
    team.clear(c.state)
    assert not team.adopt(c.state) and not team.load(c.state), "Claude in every role was asked for"


def test_a_mission_that_is_refused_changes_nothing_of_the_project(computer):
    p = Project.init(make_repo(computer.root / "r"))
    policy.trust(p.state, p.repo, False)
    chosen = detect.decided("go")
    profiles.save(p.state, chosen)
    (p.repo / "left.txt").write_text("x"); git(p.repo, "add", "left.txt")
    with pytest.raises(Exception, match="(?i)uncommitted|clean|commit"):
        cli.cmd_run(p, argparse.Namespace(text="x", cmd="run", mode="auto", max_workers=None, model=None, no_start=True))
    assert profiles.load(p.state) == chosen and not mission.load(p.state)


# ---- what the screen is told
def test_every_provider_has_one_state_and_nothing_private_is_told(computer, monkeypatch):
    claude(computer); codex(computer); agy(computer, []); computer("kimi", "#!/bin/sh\n"); computer("kilo", "#!/bin/sh\n")
    (computer.root / "home/.kimi-code/credentials").mkdir(parents=True); (computer.root / "home/.kimi-code/credentials/a.json").write_text(SECRET)
    repo = make_repo(computer.root / "r")
    seen = setup.state(repo)
    now = {p["id"]: p["state"] for p in seen["providers"]}
    assert now == {"claude": "Login required", "codex": "Ready", "agy": "Login required", "kimi": "Login required", "kilo": "Unavailable", "opencode": "Not installed", "ollama": "Not installed"}
    assert set(now.values()) <= set(setup.STATES) and "signed in on this computer (plan pro)" in seen["providers"][0]["why"]
    told = json.dumps(seen)
    assert SECRET not in told and "person@example.com" not in told and "ORG" not in told and "US$" not in told
    broker.stored().parent.mkdir(parents=True); broker.stored().write_text(OAT); broker.stored().chmod(0o600)
    assert {p["id"]: p["state"] for p in setup.state(repo)["providers"]}["claude"] == "Ready"
    broker.stored().write_text("sk-ant-api03-" + "x" * 90)
    assert {p["id"]: p["state"] for p in setup.state(repo)["providers"]}["claude"] == "Login required", "an API key is no sign-in here"


def test_only_what_the_team_uses_has_to_be_signed_in(computer):
    codex(computer)
    repo = make_repo(computer.root / "r"); p = Project.init(repo)
    look = lambda: {s["id"]: s["state"] for s in setup.steps(repo)[1]}
    assert look()["team"] == "todo" and "login" not in look()
    team.use(p.state, {r: {"provider": "codex"} for r in team.ROLES})
    assert look()["team"] == "done" and look()["login-codex"] == "done" and "login" not in look()
    assert not [w for w in setup.unprepared(policy.DEFAULTS, {"codex"}) if "Claude Code" in w]


# ---- an empty project: the CTO decides its language
def undecided(crew, kind, **more):
    (crew["p"].state / "profile.json").unlink()
    m = mission.load(crew["p"].state); m["undecided"] = True; mission.save(crew["p"].state, m)
    crew["w"].script["spec.json"] = [{**SPEC, "stack": kind, "stack_why": "it fits", **more}]


def test_the_cto_chooses_the_language_of_an_empty_project_from_the_mission(crew):
    undecided(crew, "python")
    drive(crew, 4)
    m, kept = mission.load(crew["p"].state), profiles.load(crew["p"].state)
    asked = next(text for _, name, text in crew["w"].prompts if name == "spec.json")
    assert "NOBODY CHOSE ITS LANGUAGE" in asked and "pytest" in asked
    assert m["stack"] == {"kind": "python", "name": detect.NAMES["python"], "why": "it fits"} and "undecided" not in m and kept["auto"] and "pytest" in kept["test"]


def test_a_language_this_computer_cannot_test_stops_the_mission_and_says_what_to_install(crew, monkeypatch):
    monkeypatch.setattr(detect, "available", lambda kind: "Maven is not installed: install the package `maven`")
    undecided(crew, "maven")
    m = drive(crew, 6)
    assert m["phase"] == "BLOCKED" and "install the package `maven`" in m["why"] and m["undecided"] and not profiles.load(crew["p"].state)


def test_a_stack_that_was_not_named_is_asked_again(crew):
    undecided(crew, "cobol")
    crew["w"].script["spec.json"].append({**SPEC, "stack": "python"})
    drive(crew, 6)
    assert mission.load(crew["p"].state)["stack"]["kind"] == "python"
