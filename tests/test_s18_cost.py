"""S18: what was spent, in dollars at list price, and less of it. Fake upstream and SIMULATED agents: nothing is paid."""
import http.client, json, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from dte import broker, mission, policy, prices, sandbox, tokens
from dte.project import Project
from test_core import make_repo
from test_s09r1_network import TOKEN, ask, brokered
from test_s11_mission import SPEC, drive, step, team  # noqa: F401  (fixture)

STREAM = (b'data: {"usage":{"input_tokens":10,"cache_creation_input_tokens":1000,"cache_read_input_tokens":50000,'
          b'"cache_creation":{"ephemeral_5m_input_tokens":400,"ephemeral_1h_input_tokens":600},"output_tokens":1}}\n\n'
          b'data: {"usage":{"output_tokens":200}}\n\n')
HAIKU = {"model": "claude-haiku-5-5", "messages": []}
ONE = (10 * .10 + 400 * .125 + 600 * .20 + 50000 * .01 + 200 * .50) / 1e6


def test_the_price_table_is_the_one_the_benchmarks_were_metered_with():
    probe = Path(__file__).parents[1] / "lab/probes/bench.py"
    if not probe.exists():
        pytest.skip("the benchmark's probe is not in the public tree")
    source = probe.read_text()
    metered = eval(re.search(r"^PRICE = (\{.*\})", source, re.M)[1])
    assert dict(zip(prices.KINDS, prices.PRICES["haiku-5-5"])) == {
        **{k: metered[k] for k in ("input", "output", "write_5m", "write_1h", "cache_read")}}


def test_cost_counts_every_kind_and_the_dearer_long_prompt():
    used = {"input_tokens": 0, "cache_read_input_tokens": 100_000, "output_tokens": 1000}
    assert prices.cost("claude-haiku-5-5", used) == pytest.approx((1000 + 500) / 1e6)
    assert prices.cost("claude-haiku-5-5", {**used, "input_tokens": 1}) == pytest.approx(5 * (1000 + 500 + .1) / 1e6)
    assert prices.cost("claude-sonnet-5-6", {**used, "input_tokens": 1}) == pytest.approx((10000 + 10000 + 2) / 1e6)
    assert prices.cost("claude-opus-5-6-20261001", {"output_tokens": 1000}, fast=True) == pytest.approx(.04)
    assert prices.cost("something-new", {"output_tokens": 1000}) == max(prices.cost(m, {"output_tokens": 1000}) for m in [*prices.PRICES, "x"])


def test_the_budget_in_dollars_stops_calls_and_survives_a_restart(tmp_path):
    path, proxy, server, token = brokered(tmp_path, STREAM, usd=ONE * 1.5)
    assert [ask(path, body=HAIKU)[0] for _ in range(3)] == [200, 200, 403]
    kept = json.loads((tmp_path / "usage.json").read_text())
    assert kept["usd"] == pytest.approx(2 * ONE, abs=2e-6) and kept["requests"] == 2 and kept["tokens"] == 2 * 51210
    assert (kept["input"], kept["output"], kept["cache_write"], kept["cache_read"]) == (20, 400, 2000, 100000)
    proxy.close()
    again = broker.Broker(path, token, proxy.connect, limits={"usd": ONE}, ledger=tmp_path / "usage.json")
    assert ask(path, body=HAIKU)[0] == 403
    again.close(); server.shutdown()


def test_a_counter_from_before_costs_goes_on_and_says_what_it_does_not_know(tmp_path):
    (tmp_path / "usage.json").write_text('{"requests": 3, "tokens": 90}')
    path, proxy, server, _ = brokered(tmp_path, STREAM)
    assert ask(path, body=HAIKU)[0] == 200
    kept = json.loads((tmp_path / "usage.json").read_text())
    assert kept["requests"] == 4 and kept["unpriced"] == 3 and "or more" in prices.describe(kept, True) and "US$" not in prices.describe(kept)
    assert prices.describe({"requests": 3, "tokens": 9}) == "3 requests, 9 tokens"
    proxy.close(); server.shutdown()


def test_calls_in_flight_count_against_the_limit(tmp_path):
    """Seen for real: 848 thousand tokens spent under a ceiling of 808 thousand."""
    release, arrived = threading.Event(), []

    class Slow(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"])); arrived.append(1)
            if len(arrived) > 1:
                release.wait(10)
            self.send_response(200); self.end_headers(); self.wfile.write(b'{"usage":{"input_tokens":100}}')
        log_message = lambda *a: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token = tmp_path / "t"; token.write_text(TOKEN); token.chmod(0o600)
    proxy = broker.Broker(tmp_path / "b.sock", token, lambda: http.client.HTTPConnection(*server.server_address), limits={"tokens": 250})
    assert ask(tmp_path / "b.sock")[0] == 200                      # 100 used; the largest so far is 100
    results = []
    threads = [threading.Thread(target=lambda: results.append(ask(tmp_path / "b.sock")[0])) for _ in range(2)]
    for t in threads:
        t.start()
    until = time.monotonic() + 5
    while len(arrived) < 3 and time.monotonic() < until:
        time.sleep(.01)
    assert ask(tmp_path / "b.sock")[0] == 429                      # 100 + 2 on their way: 300 of 250; it may retry
    release.set()
    for t in threads:
        t.join()
    assert ask(tmp_path / "b.sock")[0] == 403                      # now it is spent
    assert results == [200, 200] and proxy.used["tokens"] == 300 and proxy.flying == 0
    proxy.close(); server.shutdown()


def test_the_dollar_limit_is_set_like_the_others(tmp_path):
    policy.set_value(tmp_path, "api_max_usd", "2.50")
    assert policy.load(tmp_path)["api_max_usd"] == 2.5
    for wrong in ("-1", "x", "1e9", ""):
        with pytest.raises(ValueError):
            policy.set_value(tmp_path, "api_max_usd", wrong)


@pytest.mark.parametrize("model,early", [("haiku", True), ("claude-haiku-5-5", True), ("sonnet", False), ("claude-haiku-4-5", False)])
def test_only_a_model_with_a_dearer_long_prompt_compacts_before_it(tmp_path, monkeypatch, model, early):
    monkeypatch.setenv("HOME", str(tmp_path)); monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "st"))
    p = Project.init(make_repo(tmp_path / "repo"))
    text = " ".join(sandbox.Sandbox(p, dict(policy.DEFAULTS))(["claude", "--session-id", "s", "--model", model, "go"], []))
    assert ("--setenv CLAUDE_CODE_AUTO_COMPACT_WINDOW 115000 --setenv CLAUDE_AUTOCOMPACT_PCT_OVERRIDE 90" in text) == early
    assert "--setenv CLAUDE_CODE_PROMPT_CACHE_TTL 5m" in text and "CLAUDE_CODE_PROMPT_CACHE_TTL" in Path(sandbox.__file__).with_name("scrub.py").read_text()


class Metered:
    capabilities = {"usage"}
    def usage(self, sid): return {"input_tokens": 1, "output_tokens": 10, "cache_write_tokens": 0, "cache_read_tokens": 0}


def test_the_missions_own_consultations_are_accounted_once(team):
    drive(team)
    data = team["s"].load()
    assert [(c["unit"], c["phase"], c["mission"]) for c in data["consultations"]] == [
        ("CTO", "SPEC", "M1"), ("PE", "PLAN", "M1"), ("CTO", "FINAL", "M1")]
    data["roles"]["CTO"] = data["consultations"][-1]["session"]            # still in its pane
    found = tokens.account(data, {"claude": Metered()})
    assert found["agents"]["CTO final"]["output_tokens"] == 10 and "role CTO" not in found["agents"]
    sessions = {s for t in data["tasks"].values() for _, _, s in tokens.sessions(t)} | set(data["roles"].values()) \
        | {c["session"] for c in data["consultations"]}
    assert found["providers"]["claude"]["output_tokens"] == 10 * len(sessions)


def test_the_pe_gets_the_files_and_what_the_cto_found(team):
    team["w"].script["spec.json"] = [{**SPEC, "findings": ["test_ok.py:1 is the only test"]}]
    drive(team)
    spec, plan, final = (text for _, _, text in team["w"].prompts)
    assert "## Files\n" in spec and "\ntest_ok.py" in plan and "- test_ok.py:1 is the only test" in plan
    assert "## Files" not in final


def test_the_map_of_a_large_repository_stays_small(team, monkeypatch):
    names = "\n".join(f"pkg{i % 300}/mod/f{i}.py" for i in range(5000))
    monkeypatch.setattr(mission, "git", lambda *a, **k: names)
    text = mission._map(team["ctl"], "x")
    assert len(text.split("\n")) == mission.MAP_LINES + 1 and "pkg0/mod/ (17 files)" in text


def test_progress_shows_what_was_spent(team):
    drive(team)
    (team["p"].state / "api-usage.json").write_text(json.dumps(
        {"requests": 2, "tokens": 100, "usd": .5, "input": 0, "output": 10, "cache_write": 0, "cache_read": 90}))
    shown = mission.report(team["p"], team["s"].load()["tasks"])
    assert "2 requests, 100 tokens, 90% read from cache" in shown and "US$" not in shown
