"""Defects the independent review of 3.0 reproduced; each test failed before its fix."""
import json, os, re, subprocess
from pathlib import Path
import pytest
from dte import assurance, memory
from dte.claude import Claude
from test_controller import add, deliver, env, task  # noqa: F401 (fixture)

ROOT = Path(__file__).resolve().parents[1]


def events(e):
    return [json.loads(x)["event"] for x in (e["p"].state / "events.jsonl").read_text().splitlines()]


def test_half_a_character_from_a_worker_does_not_wedge_its_task(env):
    add(env, "T1"); env["ctl"].tick()
    (env["s"].outbox("T1") / "blocked.json").write_text('{"reason": "cannot \\ud800 do"}')
    for _ in range(3):
        env["ctl"].tick()
    assert task(env, "T1")["stuck"] and "codec" not in task(env, "T1")["attention"]
    assert "cannot ? do" in memory.load(env["p"].state)[0]["text"]


def test_half_a_character_from_a_reviewer_does_not_lose_its_verdict(env):
    env["w"].verdicts = []
    add(env, "T1"); env["ctl"].tick(); deliver(env, "T1")
    for _ in range(6):
        env["ctl"].tick()
        if len(env["w"].asked) == 1 and (m := re.search(r"-m dte verdict (\S+) --sha (\w+)", env["w"].asked[0])) and Path(m[1]).is_dir():
            (Path(m[1]) / "verdict.json").write_text('{"sha":"%s","decision":"CHANGES_REQUESTED","note":"bad \\ud800"}' % m[2])
    assert len(env["w"].asked) == 1 and task(env, "T1")["rounds"] == 1


def test_a_lesson_that_cannot_be_kept_holds_nothing_back(env):
    (env["p"].state / memory.FILE).mkdir()
    add(env, "T1"); env["ctl"].tick(); deliver(env, "T1", name="outside.md")
    env["ctl"].tick()
    assert task(env, "T1")["refusals"] == 1 and "lesson-lost" in events(env)


def test_the_recorded_model_is_the_one_that_ran(env, monkeypatch):
    plain = env["a"].worker
    monkeypatch.setattr(env["a"], "worker", lambda *a, model=None, **k: plain(*a, **k))
    cfg = {"ladder": ["haiku", "opus"], "recall": False}
    ctl = env["make"](adapts=lambda: cfg)
    add(env, "T1"); ctl.tick()
    cfg["ladder"] = []
    deliver(env, "T1", name="outside.md"); ctl.tick()
    assert (task(env, "T1")["model"], task(env, "T1")["models"]) == ("", ["haiku"])
    assert ctl.checkpoints.latest("T1")[0]["execution"]["model"] == env["a"].model


def test_a_transcript_of_a_terabyte_is_not_loaded(tmp_path):
    path = tmp_path / "s.jsonl"
    with open(path, "w") as f:
        f.truncate(1 << 40)                                     # sparse
    assert Claude()._parsed(path) == ({}, None, [])


def test_the_audit_prints_nothing_that_drives_the_terminal():
    evil = "ok\x1b]52;c;ZXZpbA==\x07\x1b[2J\n  OK       forged"
    row = {"state": "OK", "rule": "r", "detail": evil}
    out = assurance.render({"verdict": "OK", "mission": "M1", "decision": [row], "tasks": {"T1": [row]},
                            "requirements": [{"item": 1, "text": evil, "evidence": evil, "state": "OK"}]})
    assert "\x1b" not in out and "\x07" not in out and "\n  OK       forged" not in out


@pytest.fixture
def install(tmp_path):
    home = tmp_path / "home"; home.mkdir()
    env = {**{k: v for k, v in os.environ.items() if k != "PYTHONPATH"}, "HOME": str(home)}
    return lambda *a: subprocess.run(["bash", str(ROOT / "install.sh"), "--prefix", str(tmp_path / "at"), *a], env=env, capture_output=True, text=True)


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_an_upgrade_that_fails_leaves_the_installed_version_working(install, tmp_path):
    assert install().returncode == 0
    held = tmp_path / "at/share/dte/lib/bin"
    held.mkdir(exist_ok=True); (held / "dte-tui").write_text("old"); held.chmod(0o500)
    try:
        assert install().returncode != 0
        assert subprocess.run([tmp_path / "at/bin/dte", "--version"], capture_output=True).returncode == 0
        assert not list((tmp_path / "at/share/dte").glob("new.*"))
    finally:
        held.chmod(0o700)


def test_uninstall_removes_only_what_the_installer_put_there(install, tmp_path):
    mine = tmp_path / "at/share/dte/mine.txt"
    mine.parent.mkdir(parents=True); mine.write_text("x")
    assert install("--uninstall").returncode != 0 and mine.exists()
    assert install().returncode == 0 and install("--uninstall").returncode == 0
    assert mine.exists() and not (tmp_path / "at/share/dte/lib").exists()


def test_how_to_deliver_survives_a_compacted_conversation(env, monkeypatch):
    """BENCH-05: Claude Code summarised the conversation, the exact command was lost, and a finished task was never handed off."""
    argv = Claude("haiku").worker("s", "do it", True, standing="run exactly: X")
    assert argv[argv.index("--append-system-prompt") + 1] == "run exactly: X" and argv[-1].endswith("do it")
    assert "--append-system-prompt" not in Claude("haiku").worker("s", "do it", False)
    seen, plain = [], env["a"].worker
    monkeypatch.setattr(env["a"], "capabilities", frozenset({*env["a"].capabilities, "standing"}))
    monkeypatch.setattr(env["a"], "worker", lambda *a, standing="", **k: (seen.append((a[1], standing)), plain(*a, **k))[1])
    add(env, "T1"); env["ctl"].tick()
    [(prompt, standing)] = seen
    commands = [line for line in standing.splitlines() if " -m dte " in line]
    assert [c.split(" -m dte ")[1].split()[0] for c in commands] == ["note", "blocked", "handoff"]
    assert all(c in prompt for c in commands) and "standing" in Claude.capabilities
