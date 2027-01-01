"""What `dte tui` shows about context and limits comes from two reported sources; both are kept as received."""
import json, os, shutil, socket, subprocess, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import http.client
from pathlib import Path
import pytest
from dte import broker, claude, cli
from test_controller import env  # noqa: F401 (fixture)


def test_the_status_line_keeps_what_the_cli_says(tmp_path):
    argv = claude.Claude("haiku").worker("s-1", "p", False)
    line = json.loads(argv[argv.index("--settings") + 1])["statusLine"]
    said = {"context_window": {"used_percentage": 8}, "rate_limits": {"five_hour": {"used_percentage": 23.5, "resets_at": 1}}}
    out = subprocess.run(["sh", "-c", line["command"]], input=json.dumps(said), capture_output=True, text=True, check=True,
                         env={"PATH": os.environ["PATH"], "CLAUDE_CONFIG_DIR": str(tmp_path)})
    assert line["type"] == "command" and out.stdout == "DTE\n" and out.stderr == ""
    assert json.loads((tmp_path / "dte-status/s-1.json").read_text()) == said


def test_the_ladders_model_reaches_the_command_line():
    argv = claude.Claude("haiku").worker("s", "p", True, model="opus")
    assert argv[argv.index("--model") + 1] == "opus"


@pytest.mark.parametrize("sent,kept", [
    ({"anthropic-ratelimit-unified-5h-utilization": "0.4", "Set-Cookie": "secret", "request-id": "r"}, {"anthropic-ratelimit-unified-5h-utilization": "0.4"}),
    ({"request-id": "r"}, None)])
def test_the_broker_keeps_only_limit_headers(tmp_path, sent, kept):
    class Api(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(200)
            for k, v in sent.items(): self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b'{"usage":{"input_tokens":1,"output_tokens":2}}')
    server = HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token = tmp_path / "token"; token.write_text("t"); token.chmod(0o600)
    proxy = broker.Broker(tmp_path / "b.sock", token, lambda: http.client.HTTPConnection(*server.server_address), ledger=tmp_path / "api-usage.json")
    s = socket.socket(socket.AF_UNIX); s.connect(str(tmp_path / "b.sock"))
    body = b'{"model":"claude-haiku-5-5"}'
    s.sendall(b"POST /v1/messages HTTP/1.0\r\ncontent-length: %d\r\n\r\n%s" % (len(body), body))
    while s.recv(65536): pass
    s.close(); proxy.close(); server.shutdown(); server.server_close()
    path = tmp_path / "api-limits.json"
    assert (json.loads(path.read_text())["headers"] if path.exists() else None) == kept


BUILT = Path(__file__).resolve().parents[1] / "rust/target/release/dte-tui"


@pytest.mark.skipif(not BUILT.exists(), reason="the Command Center is not built")
def test_the_screen_shows_the_limits_and_the_context_that_were_reported(env):
    state = env["p"].state
    (state / "api-limits.json").write_text(json.dumps({"at": 1, "headers": {
        "anthropic-ratelimit-unified-5h-utilization": "0.42", "anthropic-ratelimit-unified-5h-reset": "99999999999"}}))
    out = subprocess.run([BUILT, "--state", state, "--once", "--tab", "usage", "--size", "130x30"], capture_output=True, text=True, check=True).stdout
    assert "42%" in out and "API headers" in out and "DEMO" not in out


def test_the_command_finds_the_screen_and_says_when_it_is_missing(env, monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(os, "execv", lambda path, argv: ran.append(argv))
    monkeypatch.chdir(env["p"].repo)
    run = lambda *a: cli.run(cli.parser().parse_args(["tui", *a]))
    monkeypatch.setenv("DTE_TUI_BIN", "/x/dte-tui")
    run("--ascii", "--no-motion")
    assert ran == [["/x/dte-tui", "--repo", str(env["p"].repo), "--state", str(env["p"].state), "--ascii", "--no-motion"]]
    monkeypatch.chdir(tmp_path)
    run("--demo")
    assert ran[-1] == ["/x/dte-tui", "--demo"]
    monkeypatch.delenv("DTE_TUI_BIN"); monkeypatch.setattr(cli, "PACKAGE", tmp_path); monkeypatch.setattr(shutil, "which", lambda n: None)
    with pytest.raises(cli.Stop, match="cargo build"):
        run("--demo")
