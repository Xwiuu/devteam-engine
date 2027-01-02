"""Somebody who never used DTE, with nothing but the screen: each situation they may find themselves in, up to the mission that is sent. The real
`dte`, screen and terminal (tmux); `claude` and `herdr` are stand-ins that do nothing, so no agent and no model ever runs."""
import json, os, shutil, subprocess, sys, time
from pathlib import Path
import pytest
from dte import __version__, cli, mission, policy, profiles, project, providers, setup, team
from test_core import git, make_repo

ROOT = Path(__file__).resolve().parents[1]
BUILT = ROOT / "rust/target/release/dte-tui"
drawn = pytest.mark.skipif(not BUILT.exists() or not shutil.which("tmux"), reason="needs the built Command Center and tmux")


class Person:
    """Types and reads. Nothing else of the computer is theirs."""
    def __init__(self, tmp, where, size=(130, 40), signed=True):
        self.tmp, self.name = tmp, f"dte-{os.getpid()}-{tmp.name}"[:60]
        (tmp / "bin").mkdir(exist_ok=True)
        for name in ("claude", "herdr", "systemd-run", "node"):
            (tmp / "bin" / name).write_text("#!/bin/sh\necho 1.0\n"); (tmp / "bin" / name).chmod(0o755)
        if signed:
            self.sign_in()
        env = {"HOME": tmp / "home", "XDG_STATE_HOME": tmp / "state", "XDG_RUNTIME_DIR": tmp / "run", "GIT_CONFIG_GLOBAL": "/dev/null", "LANG": "C.UTF-8", "PYTHONPATH": ROOT,
               "PATH": f"{tmp}/bin:/usr/bin:/bin", "TERM": "xterm-256color", "DTE_CLAUDE_TOKEN_FILE": tmp / "token"}
        self.env = {k: str(v) for k, v in env.items()}
        self.where = where
        given = " ".join(f"{k}='{v}'" for k, v in self.env.items())
        command = f"cd '{where}' && exec env -i {given} {sys.executable} -P -m dte tui"
        self.tmux("-f", "/dev/null", "new-session", "-d", "-s", "p", "-x", str(size[0]), "-y", str(size[1]), command)

    def sign_in(self):
        (self.tmp / "token").write_text("sk-ant-oat01-" + "FAKE" * 20); (self.tmp / "token").chmod(0o600)

    def tmux(self, *a):
        return subprocess.run(["tmux", "-L", self.name, *a], capture_output=True, text=True).stdout

    def screen(self):
        return self.tmux("capture-pane", "-p", "-t", "p")

    def sees(self, *texts, seconds=25):
        end = time.monotonic() + seconds
        while not all(t in (now := self.screen()) for t in texts):
            assert time.monotonic() < end, f"no {texts} in\n{now}"
            time.sleep(.1)
        return now

    def press(self, *keys, then):
        """Enter is only answered once the last change was read: a person sees that and presses again."""
        self.tmux("send-keys", "-t", "p", *keys)
        end = time.monotonic() + 25
        while not all(t in (now := self.screen()) for t in ([then] if isinstance(then, str) else then)):
            assert time.monotonic() < end, f"{keys}: no {then!r} in\n{now}"
            if "press enter again" in now:
                time.sleep(.5); self.tmux("send-keys", "-t", "p", *keys)
            time.sleep(.1)
        return now

    def click(self, text, then):
        now = self.sees(text).split("\n")
        time.sleep(.8)                                          # two clicks at once are one double click, and agree to nothing
        y, line = next((n, l) for n, l in enumerate(now, 1) if text in l)
        for kind in "Mm":
            self.tmux("send-keys", "-t", "p", "-l", f"\033[<0;{line.index(text) + 2};{y}{kind}")
        return self.sees(then)

    def paste(self, text):
        (self.tmp / "words").write_text(text)
        self.tmux("load-buffer", str(self.tmp / "words")); self.tmux("paste-buffer", "-p", "-t", "p")

    def leave(self):
        self.tmux("kill-server")
        subprocess.run([sys.executable, "-P", "-m", "dte", "stop"], cwd=self.where, env=self.env, capture_output=True, timeout=60)


@pytest.fixture
def person(tmp_path):
    made = []
    (tmp_path / "home").mkdir()
    def make(where, **k):
        made.append(Person(tmp_path, where, **k))
        return made[-1]
    yield make
    for p in made:
        p.leave()


@pytest.fixture
def owned(tmp_path, monkeypatch):
    """What `dte` itself reads, for what a test prepares or checks."""
    monkeypatch.setenv("HOME", str(tmp_path / "home")); monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run")); monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("DTE_CLAUDE_TOKEN_FILE", str(tmp_path / "token"))
    return tmp_path


def sent(where, text, seconds=20):
    end = time.monotonic() + seconds
    while not (m := mission.load(project.Project.open(where).state)):
        assert time.monotonic() < end, "no mission arrived"
        time.sleep(.1)
    return m["text"].strip() == text.strip()


def configured(tmp, files=("main.py",)):
    repo = make_repo(tmp / "app")
    for f in files:
        (repo / f).write_text("print(1)\n")
    git(repo, "add", "-A"); git(repo, "commit", "-q", "-m", "code")
    p = project.Project.init(repo)
    policy.trust(p.state, repo); profiles.save(p.state, profiles.builtin("python"))
    return repo, p


@drawn
def test_a_an_empty_folder(person, owned):
    here = owned / "new-app"; here.mkdir()
    who = person(here)
    who.sees("Let's create your project here", str(here))
    who.press("Enter", then="Do you trust this folder?")
    who.press("Enter", then=["please confirm", str(here)])
    who.press("Enter", then="please confirm")                              # enter is not a yes
    assert not policy.load(project.Project.open(here).state)["trusted"]
    now = who.press("y", then=["Who should be on your team?", "> Use this team", "Ready: Claude Code", "Claude Code, opus"])
    assert not any(w in now for w in ("Which language", "US$", "How much may"))
    who.press("Down", then="> Save as default team")
    who.press("Enter", then=["What are we building today?", "everything is ready"])
    text = "\n".join(f"{n}. a requirement, with q and ? in it" for n in range(900))
    who.paste(text); who.sees(f"{len(text)} of 60000")
    now = who.press("C-s", then=["ready to start?", "claude:opus: cto", "used so far"])
    assert "US$" not in now and "pending limit" not in now
    who.press("Enter", then="M1")
    assert sent(here, text)
    p = project.Project.open(here)
    assert team.load(p.state)["CTO"]["model"] == "opus" and policy.load(p.state)["api_max_usd"] == 0 and mission.load(p.state)["undecided"]
    who.leave()
    other = owned / "second"; other.mkdir()                                # the team is not asked about again
    who = person(other)
    who.sees("Let's create your project here"); time.sleep(1)
    who.press("Enter", then="Do you trust this folder?"); who.press("Enter", then="please confirm")
    who.press("y", then=["What are we building today?", "your default team"])
    who.tmux("send-keys", "-t", "p", "-l", "go"); who.press("C-s", then=["ready to start?", "claude:opus: cto"]); who.press("Enter", then="M1")
    assert sent(other, "go") and team.load(project.Project.open(other).state)["CTO"]["model"] == "opus"


@drawn
def test_b_a_folder_with_code_and_no_setup_by_mouse_on_a_small_terminal(person, owned):
    here = owned / "shop"; here.mkdir(); (here / "package.json").write_text("{}"); (here / "a.test.js").write_text("require('node:test')('a', () => {});\n")
    who = person(here, size=(80, 24))
    who.click("Create the project here", "Let's save a starting point")
    time.sleep(1); who.click("Commit these 2 file(s)", "please confirm"); who.click("yes, do it", "Do you trust this folder?")
    time.sleep(1); who.click("Trust this repository", "please confirm"); who.click("yes, do it", "Who should be on your team?")
    time.sleep(1); who.click("Developers", "who does it?")
    time.sleep(1); who.click("Claude Code", "which model?")
    time.sleep(1); who.click("haiku", "Claude Code, haiku")
    time.sleep(1); who.click("Use this team", "What are we building today?")
    who.tmux("send-keys", "-t", "p", "-l", "a quick question page"); who.sees("21 of 60000")
    who.click("[ Start mission ]", "claude:haiku: developers")
    who.click("[ Start mission ]", "M1")
    assert sent(here, "a quick question page") and profiles.load(project.Project.open(here).state)["name"] == "node"


@drawn
def test_c_a_project_of_version_3_0(person, owned):
    repo, p = configured(owned)
    marker = p.state / "project.json"                                      # as 3.0 wrote it
    marker.write_text(json.dumps({k: v for k, v in json.loads(marker.read_text()).items() if k != "version"}))
    (p.state / "settings.json").write_text(json.dumps({"max_workers": 2, "model": "haiku", "stall": 900, "unguarded": False, "isolation": "strict"}))
    kept = {f: (p.state / f).read_bytes() for f in ("policy.json", "profile.json", "settings.json")}
    who = person(repo)
    who.sees("This project comes from an earlier version", "Trust: agents may run", "chosen by you")
    who.press("Enter", then="What are we building today?")
    assert kept == {f: (p.state / f).read_bytes() for f in kept} and p.version() == __version__ and not team.load(p.state)
    who.tmux("send-keys", "-t", "p", "-l", "go on"); who.press("C-s", then="ready to start?"); who.press("Enter", then="M1")
    assert sent(repo, "go on")


@drawn
def test_d_an_interrupted_mission(person, owned):
    repo, p = configured(owned)
    mission.save(p.state, {"id": "M4", "kind": "build", "phase": "EXECUTING", "text": "the shop page", "history": [], "questions": [], "answers": [], "tasks": []})
    who = person(repo)
    who.sees("Mission M4 was interrupted. Your team is ready to start", "the shop page", "[ Resume mission ]")
    who.press("Enter", then="start the team")
    assert mission.load(p.state)["text"] == "the shop page"


@drawn
def test_e_a_provider_that_is_not_there(person, owned):
    repo, p = configured(owned)
    team.apply(p.state, "economy")
    team.save(p.state, {"QA": {"provider": "codex"}})
    who = person(repo, signed=False)
    who.sees("Connect your Claude account", "Sign in to Claude")
    who.press("Escape", then=["What are we building today?", "[ Finish the setup ]"])
    who.tmux("send-keys", "-t", "p", "-l", "a thing")
    who.press("C-s", then=["Connect your Claude account", "your text is kept"])
    who.sign_in()                                                          # in the browser, which is not ours to test
    who.press("r", then=["What are we building today?", "a thing"])
    who.press("C-s", then=["ready to start?", "Codex is not ready (not installed)"])


# ---- what the screen is told
def test_the_presets_are_valid(owned):
    for name, preset in team.BUILTIN.items():
        assert {r: team.check(r, e) for r, e in preset.items()}.keys() == set(team.ROLES), name


def test_a_preset_the_owner_named_before_stays_theirs(owned):
    state = owned / "state/dte/x"; state.mkdir(parents=True)
    mine = {r: {"provider": "claude", "model": "haiku", "fallback": []} for r in team.ROLES}
    (state.parent / "presets.json").write_text(json.dumps({"economy": mine}))
    team.apply(state, "economy")
    assert team.load(state)["CTO"]["model"] == "haiku"
    team.keep(state, "other")
    assert set(json.loads((state.parent / "presets.json").read_text())) == {"economy", "other"}


def test_codex_models_are_those_its_account_was_given(owned):
    assert providers.offered("codex") == (list(providers.SPECS["codex"].models), "documentation")
    cache = owned / "home/.codex/models_cache.json"; cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps({"models": [{"slug": "m-1", "visibility": "list"}, {"slug": "m-2", "visibility": "hide"}, {"slug": "a b\x1b", "visibility": "list"}]}))
    assert providers.offered("codex") == (["m-1"], "account")
    for broken in ("{", "[]", '{"models": 3}', '{"models": [1]}', '{"models": [{"slug": 1, "visibility": "list"}]}'):
        cache.write_text(broken)
        assert providers.offered("codex")[1] == "documentation", broken


def test_what_start_would_refuse_is_asked_before(owned, monkeypatch):
    monkeypatch.setattr(setup.guard, "available", lambda: True); monkeypatch.setattr(setup.sandbox, "limits_available", lambda: False)
    monkeypatch.setattr(setup.shutil, "which", lambda name: None if name == "herdr" else "/usr/bin/x")
    (owned / "home/.claude").mkdir(parents=True); (owned / "home/.claude/settings.json").write_text("herdr-agent-state")
    said = setup.unprepared(policy.DEFAULTS)
    assert len(said) == 3 and "herdrdev/herdr" in said[0] and "systemd" in said[1] and "integration" in said[2]
    assert len(setup.unprepared({**policy.DEFAULTS, "memory_max_mib": 0, "tasks_max": 0})) == 2


def test_where_a_folder_comes_from(owned):
    (owned / "a").mkdir(); (owned / "b").mkdir(); (owned / "b/x").touch()
    repo, p = configured(owned)
    assert [setup.origin(w, None) for w in (owned / "a", owned / "b")] == ["empty", "existing"] and setup.origin(repo, p) == "project"
    (p.state / "project.json").write_text(json.dumps({"repo": str(repo), "roots": p.roots()}))
    assert setup.origin(repo, p) == "earlier"
    p.seen()
    assert setup.origin(repo, p) == "project" and project.Project.open(repo).repo == repo


# ---- what the independent review found
def test_a_ceiling_set_while_the_team_works_holds_at_once(owned, monkeypatch, capsys):
    """Without this the review screen promised a limit that the running broker did not have."""
    repo, p = configured(owned)
    monkeypatch.setenv("DTE_CLAUDE_TOKEN_FILE", str(owned / "token"))
    proxies, seen = [], []
    real = cli.broker.Broker
    monkeypatch.setattr(cli.broker, "Broker", lambda *a, **k: proxies.append(real(*a, **k)) or proxies[-1])
    class Team:
        wrap = cli.sandbox.Sandbox.__new__(cli.sandbox.Sandbox)
        def tick(self):
            seen.append(proxies[0].limits["requests"])
            if len(seen) == 1:
                policy.set_value(p.state, "api_max_requests", "5")
            elif len(seen) == 2:
                (p.state / "policy.json").write_text("{")           # unreadable: the last ceiling stays
            else:
                raise KeyboardInterrupt
    Team.wrap.policy = policy.load(p.state)
    monkeypatch.setattr(cli, "build", lambda *a: Team()); monkeypatch.setattr(cli, "settings", lambda p: {}); monkeypatch.setattr(cli.time, "sleep", lambda s: None)
    try:
        with pytest.raises(KeyboardInterrupt):
            cli.serve(p)
    finally:
        proxies[0].close()
    assert seen == [500, 5, 5]


def test_a_preset_says_whose_login_shows(owned):
    repo, p = configured(owned)
    (p.state.parent / "presets.json").write_text(json.dumps({"economy": {"QA": {"provider": "codex", "model": None, "fallback": []}}}))
    seen = setup.state(repo)
    assert seen["exposes"]["economy"] == ["Codex"] and seen["exposes"]["balanced"] == [] and "Codex" in seen["exposes"]["multi-provider"]
    providers.save(p.state, "codex", authorized=True)
    assert setup.state(repo)["exposes"]["economy"] == []


@drawn
def test_a_refused_sign_in_shows_its_reason(person, owned):
    repo, p = configured(owned); team.apply(p.state, "claude")
    who = person(repo, signed=False)
    (who.tmp / "bin/claude").write_text("#!/bin/sh\nexit 1\n")
    who.sees("Connect your Claude account"); time.sleep(1)
    who.press("Enter", then=["ended without a token", "Press Enter to go back"])
    who.press("Enter", then="not done: Sign in to Claude")
