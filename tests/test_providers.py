"""Failure classification, adapters, registry and router. No model, no network; CLIs are stand-in scripts."""
import json
from pathlib import Path
import pytest
from dte import failure, providers, router
from dte.claude import Claude


# ---- classification: structured fields first
@pytest.mark.parametrize("signal,expected", [
    (dict(error="rate_limit", status=429, text="You've hit your weekly limit · resets 2am"), failure.QUOTA_EXHAUSTED),
    (dict(error="rate_limit", status=429, text="You've hit your session limit · resets 3pm"), failure.QUOTA_EXHAUSTED),
    (dict(error="rate_limit", status=429, text="API Error: Server is temporarily limiting requests (not your usage limit)"),
     failure.RATE_LIMITED),
    (dict(error="billing_error"), failure.QUOTA_EXHAUSTED),
    (dict(error="account_on_hold"), failure.AUTH_REQUIRED),
    (dict(error="authentication_failed"), failure.AUTH_REQUIRED),
    (dict(error="oauth_org_not_allowed"), failure.AUTH_REQUIRED),
    (dict(error="cloud_credential_error"), failure.AUTH_REQUIRED),
    (dict(error="server_error", text="API Error: Connection lost mid-response."), failure.NETWORK_ERROR),
    (dict(error="server_error", status=529, text="API Error: Repeated 529 Overloaded errors."),
     failure.PROVIDER_UNAVAILABLE),
    (dict(error="model_not_found"), failure.PROVIDER_UNAVAILABLE),
    (dict(error="invalid_request"), failure.UNKNOWN),
    (dict(error="something_new", text="rate limit weekly limit"), failure.UNKNOWN),
    (dict(error="authentication_failed", status=403, text="Failed to authenticate. API Error: 403 dte: the call or token "
          "limit of this project has been reached"), failure.PROJECT_LIMIT),        # seen for real, reported as a login
    (dict(error="authentication_failed", status=401, text="dte: the call or token limit of this project has been reached"),
     failure.AUTH_REQUIRED),
    (dict(text="Login expired"), failure.UNKNOWN),                    # text alone is never enough
])
def test_classification_uses_structured_signals(signal, expected):
    assert failure.classify(signal) == expected


def test_the_broker_says_the_limit_in_the_words_the_classifier_knows():
    source = (Path(failure.__file__).with_name("broker.py")).read_text()
    assert failure.OWN_LIMIT.removeprefix("dte: ") in source and 'f"dte: {why}"' in source
    from dte import diagnose
    assert "api_max_tokens" in diagnose.hint("PROJECT_LIMIT: no provider") and "dte login" in diagnose.hint("AUTH_REQUIRED: x")


def test_no_signal_is_no_failure():
    assert failure.classify(None) is None


def transcript(tmp_path, monkeypatch, session, *rows):
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / ".claude/projects/x" / f"{session}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def error(at, kind="rate_limit", text="You've hit your weekly limit"):
    return {"type": "assistant", "timestamp": at, "isApiErrorMessage": True, "error": kind, "apiErrorStatus": 429,
            "message": {"id": "e", "model": "<synthetic>", "content": [{"type": "text", "text": text}]}}


def reply(at, mid="m1", out=10, model="haiku"):
    return {"type": "assistant", "timestamp": at, "message": {"id": mid, "model": model, "content": [],
            "usage": {"input_tokens": 3, "output_tokens": out}}}


def test_claude_reports_only_a_current_error(tmp_path, monkeypatch):
    start = failure.epoch("2026-01-01T10:00:00.000Z")
    transcript(tmp_path, monkeypatch, "s1", error("2026-01-01T10:05:00.000Z"))
    assert Claude().failure("s1", start) == failure.QUOTA_EXHAUSTED
    assert Claude().failure("s1", start + 3600) is None                        # an older execution's error
    transcript(tmp_path, monkeypatch, "s2", error("2026-01-01T10:05:00Z"), reply("2026-01-01T10:06:00Z"))
    assert Claude().failure("s2", start) is None                               # it recovered
    assert Claude().failure("missing", start) is None


def test_claude_usage_counts_each_message_once_and_ignores_synthetic(tmp_path, monkeypatch):
    transcript(tmp_path, monkeypatch, "s", reply("t", "a", 10), reply("t", "a", 10), reply("t", "b", 5),
               error("2026-01-01T10:00:00Z"))
    assert Claude().usage("s") == {"input_tokens": 6, "output_tokens": 15, "cache_write_tokens": 0, "cache_read_tokens": 0}
    assert Claude().usage("never-ran") is None


# ---- adapters
def fake_cli(tmp_path, name, body='echo "1.2.3"'):
    exe = tmp_path / name
    exe.write_text(f"#!/bin/sh\n{body}\n"); exe.chmod(0o755)
    return exe


def test_discovery_and_version_of_installed_and_missing_clis(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    fake_cli(tmp_path, "codex", 'echo "codex-cli 9.9.9"')
    codex, kimi = providers.adapter("codex"), providers.adapter("kimi")
    assert codex.discover() == str(tmp_path / "codex") and codex.version() == "codex-cli 9.9.9"
    assert codex.availability() == (True, "")
    assert kimi.discover() is None and kimi.version() is None
    assert kimi.availability() == (False, "not installed")


def command(name, model=None, **k):
    argv = providers.adapter(name, model=model).worker("sid", "PROMPT", False, **k)
    assert argv[:2] == ["/usr/bin/python3", "-I"] and argv[3:5] == [name, "sid"] and argv[6] == "--" and providers.provider_of(argv) == name
    assert argv[5] == ("" if name == "agy" else "PROMPT")           # to its stdin
    return argv[7:]


@pytest.mark.parametrize("name,expected", [
    ("codex", ["codex", "exec", "--json", "--skip-git-repo-check", "--model", "M", "-"]),
    ("kilo", ["kilo", "run", "--format", "json", "--auto", "--model", "M"]),
    ("opencode", ["opencode", "run", "--format", "json", "--auto", "--model", "M"]),
])
def test_start_runs_the_headless_form_through_the_recorder(name, expected):
    assert command(name, "M") == expected
    a = providers.adapter(name, model="M")
    assert not a.has_session("sid") and a.failure("sid", 0) is None and a.usage("sid") is None      # nothing recorded, nothing claimed


def test_antigravity_gets_its_prompt_last_and_never_spends_credits():
    argv = command("agy", "M", writable=["/state/outbox/T1"])
    assert argv[-1] == "--print=PROMPT" and argv[argv.index("--add-dir") + 1] == "/state/outbox/T1"
    assert json.loads(argv[argv.index("--settings") + 1]) == {"useG1Credits": False}


def test_kimi_is_only_for_a_person_at_its_terminal():
    kimi = providers.adapter("kimi", model="M")
    assert "worker" not in kimi.capabilities and "review" not in kimi.capabilities and providers.SPECS["kimi"].attended
    assert kimi.role("s", "DEVOPS", False) == ["kimi", "-m", "M"]


def test_no_model_configured_means_the_cli_default():
    assert "--model" not in command("codex")


def test_ollama_is_not_an_executor():
    assert "worker" not in providers.adapter("ollama").capabilities


def test_contract_is_complete_for_every_provider():
    for name in providers.DEFAULTS:
        a = providers.adapter(name)
        for method in ("discover", "version", "availability", "worker", "has_session", "failure", "usage",
                       "progress", "loaded_skills", "shutdown"):
            assert callable(getattr(a, method)), (name, method)
        assert a.name == name and isinstance(a.capabilities, frozenset)


def test_shutdown_returns_what_would_not_die():
    assert providers.adapter("codex").shutdown(["p"], lambda targets: targets) == ["p"]


# ---- registry
def test_without_configuration_only_claude_is_authorized(tmp_path):
    reg = providers.load(tmp_path)
    assert [n for n, c in reg.items() if c["authorized"]] == ["claude"]
    assert [reg[n]["priority"] for n in ("claude", "codex", "kilo", "opencode", "kimi", "agy", "ollama")] == \
        [0, 1, 2, 3, 10, 11, 20]


def test_configuration_is_kept_and_validated(tmp_path):
    providers.save(tmp_path, "kilo", authorized=True, fallback_rank=1, model="x/y")
    providers.save(tmp_path, "kilo", max_workers=1)
    assert providers.load(tmp_path)["kilo"] == {"authorized": True, "priority": 2, "fallback_rank": 1,
                                                "model": "x/y", "max_workers": 1}
    with pytest.raises(ValueError, match="unknown provider"):
        providers.save(tmp_path, "nope", authorized=True)
    with pytest.raises(ValueError, match="unknown setting"):
        providers.save(tmp_path, "kilo", password="x")


# ---- router
def cand(name, priority=0, caps=("worker",), ok=True, **cfg):
    return router.Candidate(name, {"authorized": True, "priority": priority, **cfg}, frozenset(caps), ok,
                            "" if ok else "not installed")


def test_priority_wins_and_every_rejection_has_a_reason():
    pool = [cand("off", -1, authorized=False), cand("gone", 0, ok=False), cand("weak", 0, caps=()),
            cand("b", 2), cand("a", 1)]
    choice, why = router.route(pool, needs={"worker"})
    assert choice == "a"
    assert why == {"off": "not authorized", "gone": "not installed", "weak": "lacks worker"}


def test_capabilities_down_marks_concurrency_memory_and_budget_exclude():
    pool = [cand("a", 0), cand("b", 1, max_workers=1), cand("c", 2, budget_output_tokens=100),
            cand("d", 3, budget_output_tokens=100), cand("e", 4, memory_mib=9000), cand("f", 5)]
    choice, why = router.route(pool, needs={"worker"}, down={"a": "QUOTA_EXHAUSTED"}, running={"b": 1},
                               used={"c": 100}, available_mib=8000)
    assert choice == "f"
    assert why["a"] == "marked down: QUOTA_EXHAUSTED" and why["b"] == "concurrency limit (1)"
    assert why["c"] == "budget exhausted (100/100 output tokens)"
    assert why["d"] == "budget set but usage is not measurable"
    assert why["e"].startswith("needs 9000 MiB")


def test_history_breaks_a_tie_only_when_both_have_it():
    pool = [cand("a", 1), cand("b", 1)]
    assert router.route(pool, history={"b": {"integrated": 9, "failed": 0}})[0] == "a"
    both = {"a": {"integrated": 1, "failed": 3}, "b": {"integrated": 3, "failed": 1}}
    assert router.route(pool, history=both)[0] == "b"


def test_fallback_order_applies_on_failover_and_excludes_the_failed_one():
    pool = [cand("claude", 0), cand("codex", 1), cand("kilo", 2, fallback_rank=1)]
    assert router.route(pool, exclude={"claude"}, failover=True)[0] == "kilo"
    assert router.route(pool, exclude={"claude"})[0] == "codex"
    assert router.route([cand("claude")], exclude={"claude"})[0] is None


def test_reviewer_ignores_user_customisations_that_a_worker_could_have_written():
    argv = Claude("m").reviewer("sid", "PROMPT")
    assert "--safe-mode" in argv and argv[-1] == "PROMPT" and argv[1:3] == ["--session-id", "sid"]


def test_claude_has_no_extra_directories_to_be_told_of():
    assert Claude("m").worker("s", "P", False, writable=["/x"])[-3:] == ["--model", "m", "P"]
