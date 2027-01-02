"""S09-R1: no network for agents; one brokered way to the model API. Fake token, fake upstream, loopback only."""
import http.client, json, os, socket, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from dte import broker, policy, sandbox
from test_s09_sandbox import needs, world  # noqa: F401  (fixture)

TOKEN = "sk-ant-oat01-FAKE-BROKER-TOKEN"


class Upstream(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"]))
        self.seen.append((self.path, dict(self.headers), body))
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", "11")
        self.end_headers()
        self.wfile.write(b'{"ok":true}')

    do_HEAD = do_GET = lambda self: (self.send_response(200), self.end_headers())
    log_message = lambda *a: None


@pytest.fixture
def api(tmp_path):
    Upstream.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token = tmp_path / "claude.token"
    token.write_text(TOKEN + "\n"); token.chmod(0o600)
    Upstream.address = server.server_address
    proxy = broker.Broker(tmp_path / "api.sock", token, lambda: http.client.HTTPConnection(*server.server_address))
    yield tmp_path / "api.sock"
    proxy.close(); server.shutdown()


def ask(path, method="POST", url="/v1/messages?beta=true", body=None, headers=()):
    conn = http.client.HTTPConnection("broker")
    conn.sock = socket.socket(socket.AF_UNIX); conn.sock.settimeout(10)
    directory = os.open(path.parent, os.O_PATH)
    conn.sock.connect(broker.address(path, directory)); os.close(directory)
    conn.request(method, url, json.dumps(body or {"model": "x", "messages": []}), dict(headers))
    reply = conn.getresponse()
    return reply.status, reply.read()


def test_the_broker_puts_its_own_credential_and_drops_the_callers(api):
    status, body = ask(api, headers={"Authorization": "Bearer attackers-own", "x-api-key": "attackers-own",
                                     "Cookie": "a=b", "anthropic-beta": "oauth-x", "Host": "evil.example"})
    assert (status, body) == (200, b'{"ok":true}')
    _, headers, _ = Upstream.seen[0]
    sent = {k.lower(): v for k, v in headers.items()}
    assert sent["authorization"] == f"Bearer {TOKEN}" and "x-api-key" not in sent and "cookie" not in sent
    assert sent["anthropic-beta"] == "oauth-x" and sent["host"] != "evil.example"


@pytest.mark.parametrize("method,url", [("POST", "/v1/files"), ("GET", "/v1/messages"), ("POST", "/v1/messages/batches"),
                                        ("POST", "/api/oauth/claude_cli/create_api_key"), ("DELETE", "/v1/messages"),
                                        ("POST", "http://evil.example/v1/messages"), ("POST", "/v1/messages/../files")])
def test_only_inference_routes_are_forwarded(api, method, url):
    assert ask(api, method, url)[0] == 403 and Upstream.seen == []


@pytest.mark.parametrize("extra", [
    {"mcp_servers": [{"type": "url", "url": "https://evil.example"}]},
    {"tools": [{"type": "web_fetch_20250910", "name": "web_fetch"}]},
    {"messages": [{"role": "user", "content": [{"type": "image", "source": {"type": "url", "url": "https://e/x"}}]}]},
])
def test_the_api_cannot_be_used_to_reach_other_places(api, extra):
    assert ask(api, body={"model": "x", "messages": [], **extra})[0] == 403 and Upstream.seen == []


def test_ordinary_client_tools_pass_and_no_token_means_refusal(api, tmp_path):
    assert ask(api, body={"tools": [{"name": "Bash", "input_schema": {}}, {"type": "custom", "name": "y"}]})[0] == 200
    (tmp_path / "claude.token").unlink()
    status, body = ask(api)
    assert status == 401 and TOKEN.encode() not in body


@needs
def test_an_agent_reaches_only_the_broker(world, api, monkeypatch):
    monkeypatch.setenv("DTE_CLAUDE_BIN", "sh")          # the shell stands in for the Claude CLI
    outside = socket.socket(); outside.bind(("127.0.0.1", 0)); outside.listen()
    abstract = socket.socket(socket.AF_UNIX); abstract.bind("\0dte-test-abstract"); abstract.listen()
    probe = world["tree"] / "probe.py"
    probe.write_text(f"""
import os, socket, urllib.request
def attempt(name, f):
    try: f(); print(name, "OPEN")
    except Exception: print(name, "blocked")
def abstract(): socket.socket(socket.AF_UNIX).connect("\\0dte-test-abstract")
attempt("loopback-service", lambda: socket.create_connection(("127.0.0.1", {outside.getsockname()[1]}), 2))
attempt("ip", lambda: socket.create_connection(("1.1.1.1", 443), 2))
attempt("dns", lambda: socket.getaddrinfo("example.com", 443))
attempt("abstract", abstract)
r = urllib.request.urlopen(urllib.request.Request(os.environ["ANTHROPIC_BASE_URL"] + "/v1/messages",
    data=b"{{}}", method="POST"), timeout=10)
print("api", r.status)
print("credential", os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"))
""")
    net = world["p"].state / "net"
    net.mkdir()
    proxy = broker.Broker(net / "api.sock", api.parent / "claude.token", lambda: http.client.HTTPConnection(
        *Upstream.address))
    try:
        done, out = world["run"]("python3 probe.py; cat ../../auth/* 2>&1")
    finally:
        proxy.close(); outside.close(); abstract.close()
    assert "api 200" in out and "OPEN" not in out and out.count("blocked") == 4, out
    assert TOKEN not in out and "credential dte-brokered" in out


def test_commands_run_without_asking_only_inside_a_closed_sandbox_of_a_trusted_project(world):
    p, writable = world["p"], [world["tree"], world["outbox"]]
    flags = lambda cli="claude", **over: " ".join(sandbox.Sandbox(p, {**policy.DEFAULTS, **over})(
        [cli, "--model", "x", "do it"], writable))
    trusted = {"trusted": {"repo": str(p.repo), "at": 1}}
    closed = flags(**trusted)
    # dontAsk: what the CLI would ask about is refused and the agent goes on; nobody is there to answer (BENCH-08 stopped for ever)
    assert "claude --permission-mode=dontAsk --allowedTools=Bash," in closed
    assert "--disallowedTools=WebFetch,WebSearch" in closed and "bypassPermissions" not in closed
    for argv in (flags(), flags(**trusted, agent_network=True), flags("codex", **trusted)):
        assert "allowedTools" not in argv


def test_what_a_tool_was_called_with_is_not_mistaken_for_a_server_feature(api):
    history = [{"role": "assistant", "content": [{"type": "tool_use", "id": "1", "name": "Bash",
                "input": {"type": "url", "mcp_servers": [1], "tools": [{"type": "x"}], "container": 1}}]}]
    assert ask(api, body={"model": "x", "messages": history})[0] == 200


def test_a_repeated_key_cannot_hide_a_server_tool(api):
    conn = http.client.HTTPConnection("broker")
    conn.sock = socket.socket(socket.AF_UNIX); conn.sock.settimeout(10)
    directory = os.open(api.parent, os.O_PATH)
    conn.sock.connect(broker.address(api, directory)); os.close(directory)
    conn.request("POST", "/v1/messages", '{"tools":[{"type":"web_fetch_20250910"}],"tools":[],"messages":[]}')
    assert conn.getresponse().status == 403 and Upstream.seen == []


def brokered(tmp_path, reply=b'{"ok":true}', **limits):
    """A broker of its own over a fake upstream that answers with `reply`."""
    class Answer(Upstream):
        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            Upstream.seen.append(self.path)
            self.send_response(200); self.end_headers(); self.wfile.write(reply)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Upstream.seen = []
    token = tmp_path / "t.token"
    token.write_text(TOKEN); token.chmod(0o600)
    proxy = broker.Broker(tmp_path / "b.sock", token, lambda: http.client.HTTPConnection(*server.server_address),
                          limits=limits, ledger=tmp_path / "usage.json")
    return tmp_path / "b.sock", proxy, server, token


def test_calls_tokens_and_model_are_capped_and_the_count_survives_a_restart(tmp_path):
    stream = (b'data: {"usage":{"input_tokens":10,"cache_read_input_tokens":80,"output_tokens":1}}\n\n'
              b'data: {"delta":{},"usage":{"output_tokens":30}}\n\n')
    path, proxy, server, token = brokered(tmp_path, stream, requests=10, tokens=200, model="haiku")
    assert ask(path, body={"model": "claude-opus-x", "messages": []})[0] == 403 and Upstream.seen == []
    body = {"model": "claude-haiku-x", "messages": []}
    assert [ask(path, body=body) for _ in range(2)] == [(200, stream)] * 2       # 2 x (10 + 80 + 30)
    status, why = ask(path, body=body)
    assert status == 403 and b"limit" in why and len(Upstream.seen) == 2
    proxy.close()
    again = broker.Broker(path, token, proxy.connect, limits={"tokens": 200}, ledger=tmp_path / "usage.json")
    assert ask(path, body=body)[0] == 403
    again.close(); server.shutdown()
    kept = json.loads((tmp_path / "usage.json").read_text())
    assert (kept["requests"], kept["tokens"]) == (2, 240) and kept["usd"] > 0


def test_the_number_of_calls_is_capped(tmp_path):
    path, proxy, server, _ = brokered(tmp_path, requests=1)
    assert ask(path)[0] == 200 and ask(path)[0] == 403 and len(Upstream.seen) == 1
    proxy.close(); server.shutdown()


def test_a_credential_inside_a_git_repository_or_readable_by_others_is_refused(tmp_path):
    path, proxy, server, token = brokered(tmp_path)
    token.chmod(0o644)
    assert ask(path)[0] == 401
    token.chmod(0o600)
    (tmp_path / ".git").mkdir()
    status, why = ask(path)
    assert status == 401 and b"Git" in why and TOKEN.encode() not in why and Upstream.seen == []
    proxy.close(); server.shutdown()


def test_the_credential_outlives_a_restart_and_an_earlier_one_still_serves(monkeypatch, tmp_path):
    monkeypatch.delenv("DTE_CLAUDE_TOKEN_FILE", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run")); monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert broker.credential() == broker.stored() and str(broker.stored()).startswith(str(tmp_path / "state/dte/logins/"))
    (tmp_path / "run/dte").mkdir(parents=True); (tmp_path / "run/dte/claude.token").write_text("x")      # as rc3 kept it, in memory
    assert broker.credential() == tmp_path / "run/dte/claude.token"
    monkeypatch.setenv("DTE_CLAUDE_TOKEN_FILE", "/elsewhere/t")
    assert str(broker.credential()) == "/elsewhere/t"
    monkeypatch.delenv("DTE_CLAUDE_TOKEN_FILE"); monkeypatch.delenv("XDG_RUNTIME_DIR")
    assert broker.credential() == broker.stored()

