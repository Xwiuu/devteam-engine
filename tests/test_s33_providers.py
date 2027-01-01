"""Other providers: what their CLIs report, their way out, their login. Stand-in CLIs and servers; no model, no account."""
import json, os, socket, subprocess, sys, threading, time
from pathlib import Path
import pytest
from dte import egress, failure, guard, policy, providers, sandbox, setup
from dte.project import Project
from test_core import make_repo

RUNNER = str(providers.RUNNER)
needs = pytest.mark.skipif(not guard.available(), reason="bubblewrap cannot confine here")


def run(tmp_path, provider, lines, code=0, err="", home=None, prompt="DO IT"):
    script = tmp_path / "cli.sh"
    (tmp_path / "out.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
    script.write_text(f"cat > {tmp_path}/stdin; cat {tmp_path}/out.jsonl; echo '{err}' >&2; exit {code}\n")
    r = subprocess.run([sys.executable, "-I", RUNNER, provider, "sid-1", prompt, "--", "sh", str(script)], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "DTE_SESSION_DIR": str(tmp_path / "rec"), "CODEX_HOME": str(home or tmp_path / "none")})
    return r, json.loads((tmp_path / "rec/sid-1.json").read_text())


CODEX = [{"type": "thread.started", "thread_id": "0199a213-81c0-7800-8aa1-bbab2a035a53"},
         {"type": "item.started", "item": {"type": "command_execution", "command": "ls"}},
         {"type": "item.completed", "item": {"type": "agent_message", "text": "done"}},
         {"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 7}}]


def test_codex_events_become_one_record(tmp_path):
    r, rec = run(tmp_path, "codex", CODEX)
    assert r.returncode == 0 and "$ ls" in r.stdout and "done" in r.stdout and (tmp_path / "stdin").read_text() == "DO IT"
    assert rec["state"] == "FINISHED" and rec["native"].startswith("0199a213") and rec["error"] is None
    assert rec["tokens"] == {"input": 60, "cache_read": 40, "output": 7} and rec["limits"] == [] and "window" not in rec


def test_codex_limits_and_context_come_from_its_own_rollout(tmp_path):
    home = tmp_path / "cx"
    day = home / "sessions/2027/01/01"
    day.mkdir(parents=True)
    (day / f"rollout-x-{CODEX[0]['thread_id']}.jsonl").write_text(
        json.dumps({"type": "turn_context", "payload": {"model": "gpt-x"}}) + "\n" + json.dumps({"type": "event_msg", "payload": {
            "type": "token_count", "info": {"total_token_usage": {"input_tokens": 500, "cached_input_tokens": 400, "output_tokens": 9},
                                            "last_token_usage": {"total_tokens": 300}, "model_context_window": 1000},
            "rate_limits": {"primary": {"used_percent": 12.5, "window_minutes": 300, "resets_at": 99}, "secondary": None}}}) + "\n")
    _, rec = run(tmp_path, "codex", CODEX, home=home)
    assert rec["tokens"]["input"] == 100 and rec["context"] == 300 and rec["window"] == 1000 and rec["model"] == "gpt-x"
    assert rec["limits"] == [{"name": "five hour", "used_percent": 12.5, "resets_at": 99}]


def test_antigravity_events(tmp_path):
    done = lambda **k: {"event": "step_update", "step_update": {"state": "DONE", **k}}
    used = {"input_tokens": 50, "cache_read_tokens": 20, "output_tokens": 5, "total_tokens": 55}
    _, rec = run(tmp_path, "agy", [{"event": "init", "conversation_id": "conv-123456", "init": {"model": "m"}},
                                   done(step_type="tool", tool_name="run_command", tool_info={"parameters": {"CommandLine": "ls"}}),
                                   done(step_type="agent_response", text_delta="hi", usage=used), {"event": "result", "result": {"status": "SUCCESS"}}], prompt="")
    assert (rec["state"], rec["native"], rec["tokens"], rec["context"], rec["tools"]) == \
        ("FINISHED", "conv-123456", {"input": 30, "cache_read": 20, "output": 5}, 55, {"run_command": 1})


def test_opencode_events(tmp_path):
    _, rec = run(tmp_path, "opencode", [{"type": "step_finish", "sessionID": "ses_abcdef", "part": {"tokens": {"input": 9, "output": 1, "cache": {"read": 2}}, "cost": 0.01}}])
    assert rec["state"] == "FINISHED" and rec["native"] == "ses_abcdef" and rec["cost_usd"] == 0.01 and rec["context"] == 12


@pytest.mark.parametrize("provider,lines,err,kind", [
    ("codex", [CODEX[0], {"type": "turn.failed", "error": {"message": "You have hit your usage limit."}}], "", failure.QUOTA_EXHAUSTED),
    ("codex", [], "unexpected status 401 Unauthorized", failure.AUTH_REQUIRED),
    ("agy", [{"event": "result", "result": {"status": "ERROR", "error": "RESOURCE_EXHAUSTED (429): QUOTA_EXHAUSTED"}}], "", failure.QUOTA_EXHAUSTED),
    ("opencode", [{"type": "error", "sessionID": "ses_abcdef", "error": {"name": "ContextOverflowError", "data": {"message": "x"}}}], "", failure.CONTEXT_EXHAUSTED),
    ("kilo", [{"type": "error", "error": {"name": "APIError", "data": {"message": "busy", "statusCode": 503}}}], "", failure.PROVIDER_UNAVAILABLE),
    ("codex", [], "segfault", failure.UNKNOWN),
])
def test_a_failed_turn_is_classified_for_the_controller(tmp_path, provider, lines, err, kind):
    unit = tmp_path / f"state/agent-home/T1/{provider}/{providers.RECORDS}"
    unit.mkdir(parents=True)
    _, rec = run(tmp_path, provider, lines, code=1, err=err)
    (unit / "sid-1.json").write_text(json.dumps(rec))
    a = providers.adapter(provider, None, tmp_path / "state")
    assert rec["state"] == "FAILED" and a.failure("sid-1", 0) == kind and a.failed_at("sid-1") and a.finished_at("sid-1") is None
    assert a.failure("sid-1", time.time() + 60) is None                         # an older execution's


def test_a_resumed_session_uses_the_native_name_and_hostile_records_are_harmless(tmp_path):
    unit = tmp_path / f"agent-home/T1/codex/{providers.RECORDS}"
    unit.mkdir(parents=True)
    a, path = providers.adapter("codex", None, tmp_path), unit / "s.json"
    path.write_text(json.dumps({"native": "0199a213-81c0"}))
    argv = a.worker("s", "P", True)
    assert argv[7:10] == ["codex", "exec", "resume"] and argv[-2:] == ["0199a213-81c0", "-"] and "interrupted" in argv[5]
    for bad in ('[1]', '{"native": "--help"}', '{"native": {"a": 1}, "at": "x", "tokens": [1], "state": "FAILED", "error": 3}', "[" * 5000):
        path.write_text(bad)
        assert not a.has_session("s") and a.usage("s") is None and a.failure("s", 0) is None and a.progress("s") == 0
    path.unlink()
    path.symlink_to("/etc/passwd")
    assert a.record("s") == {}


def test_silence_ends_a_cli_that_waits_for_ever(tmp_path):
    r = subprocess.run([sys.executable, "-I", RUNNER, "kilo", "sid-1", "P", "--", "sleep", "60"], capture_output=True, text=True, timeout=30,
                       env={**os.environ, "DTE_SESSION_DIR": str(tmp_path), "DTE_SILENCE": "1"})
    rec = json.loads((tmp_path / "sid-1.json").read_text())
    assert r.returncode and rec["state"] == "FAILED"
    assert failure.classify_text(rec["error"]["code"], None, rec["error"]["text"]) == failure.PROVIDER_UNAVAILABLE


# ---- the way out
def ask(path, line):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        s.connect(str(path))
        s.sendall(line)
        return s.recv(4096)


def test_only_the_providers_addresses_are_reached(tmp_path):
    reached, said = [], []

    def connect(host, port):
        reached.append((host, port))
        a, b = socket.socketpair()
        threading.Thread(target=lambda: (b.sendall(b"echo:" + b.recv(100)), b.close()), daemon=True).start()
        return a
    sock = tmp_path / "e.sock"
    e = egress.Egress(sock, "codex", ["chatgpt.com"], connect=connect, event=said.append)
    try:
        assert sock.stat().st_mode & 0o77 == 0
        for bad in ("auth.openai.com:443", "chatgpt.com:22", "127.0.0.1:443", "chatgpt.com.evil.org:443", "evilchatgpt.com:443", "auth.openai.com:443"):
            assert b"403" in ask(sock, f"CONNECT {bad} HTTP/1.1\r\n\r\n".encode()), bad
        assert b"405" in ask(sock, b"GET http://chatgpt.com/ HTTP/1.1\r\n\r\n") and reached == []
        assert said.count("auth.openai.com") == 1                               # once an hour, not per attempt
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(5)
            s.connect(str(sock))
            s.sendall(b"CONNECT chatgpt.com:443 HTTP/1.1\r\n\r\n")
            assert b"200" in s.recv(100)
            s.sendall(b"hello")
            assert s.recv(100) == b"echo:hello" and reached == [("chatgpt.com", 443)]
    finally:
        e.close()
    assert not sock.exists()


def test_ways_follow_the_owners_authorization(tmp_path):
    (tmp_path / "net-kilo").mkdir()
    (tmp_path / "net-kilo/egress.sock").touch()
    w = egress.Ways(tmp_path, lambda: providers.load(tmp_path), providers.SPECS)
    w.sync()
    assert not w.open and not (tmp_path / "net-kilo/egress.sock").exists()       # what a dead controller left
    providers.save(tmp_path, "opencode", authorized=True, hosts=["api.groq.com"])
    w.sync()
    assert "api.groq.com" in w.open["opencode"].hosts and (tmp_path / "net-opencode/egress.sock").exists()
    providers.save(tmp_path, "opencode", authorized=False)
    w.sync()
    assert not w.open and not (tmp_path / "net-opencode/egress.sock").exists()
    with pytest.raises(ValueError, match="not host names"):
        providers.save(tmp_path, "opencode", hosts=["127.0.0.1"])


# ---- the login
@pytest.fixture
def box(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".codex").mkdir(parents=True)
    (home / ".codex/auth.json").write_text("FAKE-CODEX")
    (home / ".codex/config.toml").write_text("FAKE-MCP-KEY")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local/state"))
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", "FAKE-OWNER-CONFIG")
    monkeypatch.setenv("OPENAI_API_KEY", "FAKE-KEY")
    p = Project.init(make_repo(home / "repo"))
    for name in ("agy", "kimi"):
        where = providers.logins(p.state, name) / providers.SPECS[name].account.replace("*", "kimi-code")
        where.parent.mkdir(parents=True)
        where.write_text(f"FAKE-{name}")
    out = p.state / "reviews/T1-1"
    out.mkdir(parents=True)
    make = sandbox.Sandbox(p, {**policy.DEFAULTS, "memory_max_mib": 0, "tasks_max": 0})

    def inside(cli, script):
        argv = make([cli, "x"], [out])
        i = len(argv) - 1 - argv[::-1].index(str(sandbox.PACKAGE / "dte/scrub.py"))      # the one inside
        r = subprocess.run([*argv[:i + 1], "sh", "-c", script], cwd=p.repo, capture_output=True, text=True, timeout=40)
        return r.stdout + r.stderr
    return dict(p=p, home=home, inside=inside)


@needs
def test_each_cli_sees_its_own_login_read_only_and_no_other(box):
    look = 'cat "$CODEX_HOME/auth.json" $HOME/.codex/* "$KIMI_CODE_HOME"/credentials/* $HOME/.gemini/antigravity-cli/* 2>/dev/null; env'
    for name in ("codex", "agy", "kimi", "opencode"):
        assert "FAKE" not in box["inside"](name, look), name                    # no way out: no login
    for name in ("codex", "agy", "kimi"):
        d = box["p"].state / f"net-{name}"
        d.mkdir()
        (d / "egress.sock").touch()
    seen = {n: box["inside"](n, look) for n in ("codex", "agy", "kimi", "opencode", "claude")}
    for name, mark in (("codex", "FAKE-CODEX"), ("agy", "FAKE-agy"), ("kimi", "FAKE-kimi")):
        assert mark in seen[name] and seen[name].count("FAKE") == 1, (name, seen[name])
    assert "FAKE" not in seen["opencode"] and "FAKE" not in seen["claude"]
    box["inside"]("codex", 'echo x > "$CODEX_HOME/auth.json"; mv "$CODEX_HOME/auth.json" /tmp/a')
    assert (box["home"] / ".codex/auth.json").read_text() == "FAKE-CODEX"


@needs
def test_the_sign_in_box_holds_nothing_of_the_owners_home(box):
    own = box["home"] / "signin"
    own.mkdir()
    r = subprocess.run(setup.boxed(own, box["home"], ["sh", "-c", "cat ~/.codex/* 2>/dev/null; ls -A ~; env; echo T > ~/token; ls /run/user 2>/dev/null"]),
                       capture_output=True, text=True, timeout=30)
    assert "FAKE" not in r.stdout and ".codex" not in r.stdout and (own / "token").read_text() == "T\n", r.stderr


def test_codex_config_written_by_dte_never_follows_a_link_an_agent_left(tmp_path):
    (tmp_path / "victim").write_text("keep")
    (tmp_path / "config.toml").symlink_to(tmp_path / "victim")
    sandbox.Sandbox._write(tmp_path / "config.toml", "new")
    assert (tmp_path / "victim").read_text() == "keep" and (tmp_path / "config.toml").read_text() == "new"


def test_a_missing_sign_in_says_what_to_do(tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/agy").write_text("#!/bin/sh\n")
    (tmp_path / "bin/agy").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:/usr/bin:/bin")
    assert providers.adapter("agy", None, tmp_path / "s").availability() == (False, "not signed in: `dte provider login agy`")
    with pytest.raises(setup.Refused, match="your own"):
        setup.sign_in(tmp_path, "codex")


# ---- from the security review of 3.1
@needs
def test_a_link_left_by_an_antigravity_agent_opens_nothing_of_the_owner(box):
    (box["home"] / ".ssh").mkdir(); (box["home"] / ".ssh/id").write_text("FAKE-SSH")
    first = box["inside"]("agy", f'cd {box["p"].state}/agent-home/T1-1/agy && rm -rf .gemini && ln -s {box["home"]} .gemini; ln -s {box["home"]} ../agy-gemini 2>/dev/null; '
                                 f'mv ~/.gemini /tmp/g; echo kept > ~/.gemini/note')
    seen = box["inside"]("agy", "cat ~/.gemini/note ~/.gemini/.ssh/id ~/.ssh/id; echo owned > ~/.gemini/owned")
    assert "kept" in seen and "FAKE-SSH" not in seen, (first, seen)
    assert not (box["home"] / "owned").exists()


@needs
def test_no_process_inside_shows_the_owners_environment(box):
    (box["p"].state / "net-agy").mkdir(); sock = box["p"].state / "net-agy/egress.sock"; sock.touch()
    for cli in ("claude", "agy"):
        seen = box["inside"](cli, "cat /proc/[0-9]*/environ | tr '\\0' '\\n'; echo END")
        assert "END" in seen and "HOME=" in seen and "FAKE" not in seen, cli


@needs
def test_one_provider_cannot_plant_files_for_another(box):
    box["inside"]("claude", f'mkdir -p {box["p"].state}/agent-home/T1-1/codex; echo x > {box["p"].state}/agent-home/T1-1/codex/hooks.json')
    assert "hooks.json" not in box["inside"]("codex", 'ls "$CODEX_HOME"')


@pytest.mark.parametrize("record", ['{"at": Infinity}', '{"at": 1e999}', '{"at": NaN}', '{"state":"FAILED","at":5,"error":{"code":[],"status":{},"text":[1]}}',
                                    '{"at": true, "tokens": {"output": -999, "input": true}}', '{"state":"FAILED","at":9e9,"error":{}}', '{"tokens": [1]}'])
def test_a_hostile_record_neither_raises_nor_lowers_what_was_used(tmp_path, record):
    where = tmp_path / "agent-home/T1/codex" / providers.RECORDS
    where.mkdir(parents=True); (where / "s.json").write_text(record)
    a = providers.Codex(state=tmp_path)
    assert a.progress("s") in (0, 50) and a.usage("s") is None
    a.failure("s", 0), a.ended("s", 0), a.failed_at("s"), a.finished_at("s"), a.native("s")


def test_a_file_swapped_for_a_fifo_or_a_link_never_blocks_the_reader(tmp_path):
    from dte.store import read_regular
    f = tmp_path / "f"
    os.mkfifo(f); assert read_regular(f) is None
    f.unlink(); f.symlink_to("/dev/zero"); assert read_regular(f) is None
    f.unlink(); f.write_bytes(b"x" * 11); assert read_regular(f, 10) is None and read_regular(f, 11) == b"x" * 11


def test_connections_are_limited_and_a_closed_way_ends_its_tunnels(tmp_path):
    far = []
    def connect(host, port):
        a, b = socket.socketpair()
        far.append(b)
        return a
    way = egress.Egress(tmp_path / "s", "codex", ("x.test",), connect)
    def opened():
        c = socket.socket(socket.AF_UNIX); c.settimeout(5); c.connect(str(tmp_path / "s"))
        try:
            c.sendall(b"CONNECT x.test:443 HTTP/1.1\r\n\r\n")
            return c, c.recv(99)
        except OSError:
            return c, b""
    held = [opened() for _ in range(way.most)]
    assert all(b"200" in said for _, said in held)
    assert opened()[1] == b""
    way.close()
    assert held[0][0].recv(9) == b""


def test_looking_at_a_folder_runs_nothing_it_configures(tmp_path):
    from dte import bootstrap
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    for key, value in (("core.fsmonitor", f"touch {tmp_path}/ran; true"), ("filter.x.clean", f"touch {tmp_path}/ran; cat")):
        subprocess.run(["git", "-C", tmp_path, "config", key, value], check=True)
    (tmp_path / ".gitattributes").write_text("* filter=x\n"); (tmp_path / "a").write_text("1")
    assert bootstrap.look(tmp_path)["loose"] == [".gitattributes", "a"] and not (tmp_path / "ran").exists()
