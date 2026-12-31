"""The model ladder and the lessons: decided by rules, off by default, and always within what the owner allowed."""
import json
import pytest
from dte import adaptive, cli, context, memory, policy
from test_controller import add, deliver, env, task  # noqa: F401 (fixture)

LADDER = ["haiku", "sonnet", "opus"]


def one(scope=("src/a.py",), **more):
    return {"scope": list(scope), "refusals": 0, "delivery": "NONE", **more}


def test_without_a_ladder_nothing_is_chosen():
    assert adaptive.choose(one(), [], {}) == (None, "")


@pytest.mark.parametrize("task,risk,model", [
    (one(), "low", "haiku"), (one(), "medium", "haiku"), (one(), "high", "sonnet"), (one(), "critical", "opus"),
    (one(["src/auth/token.py"]), "low", "sonnet"), (one(["docs/auth.md"]), "critical", "haiku"),
    (one(refusals=1), "low", "sonnet"), (one(rounds=2), "low", "opus"), (one(refusals=1, rounds=2), "high", "opus")])
def test_rung(task, risk, model):
    chosen, why = adaptive.choose(task, LADDER, {}, {"risk": risk})
    assert chosen == model and why


def test_the_record_raises_the_first_rung_only_with_enough_of_it():
    def past(good, bad):
        return {f"T{n}": {"models": ["haiku"], "delivery": "INTEGRATED", "refusals": int(n >= good)} for n in range(good + bad)}
    assert adaptive.choose(one(), LADDER, past(1, 3))[0] == "haiku"           # four tasks say nothing
    assert adaptive.choose(one(), LADDER, past(1, 4))[0] == "sonnet"
    assert adaptive.choose(one(), LADDER, past(3, 2))[0] == "haiku"
    assert adaptive.record(past(1, 4)) == {"haiku": (1, 5)}


def test_never_down_within_a_task():
    assert adaptive.choose(one(model="opus", model_why="x"), LADDER, {}) == ("opus", "x")


def test_the_owners_policy_wins():
    assert adaptive.allowed(LADDER, "haiku") == ["haiku"] and adaptive.allowed(LADDER, "") == LADDER


@pytest.mark.parametrize("ladder", [["haiku", "haiku"], ["--dangerous"], ["a b"], [""]])
def test_a_ladder_is_a_list_of_different_model_names(tmp_path, ladder):
    with pytest.raises(ValueError):
        adaptive.save(tmp_path, ladder=ladder)


def test_a_refused_delivery_climbs_one_rung_and_teaches(env, monkeypatch):
    seen = []
    agent = env["a"]
    plain = agent.worker
    monkeypatch.setattr(agent, "worker", lambda *a, model=None, **k: (seen.append((model, a[1])), plain(*a, **k))[1])
    ctl = env["make"](adapts=lambda: {"ladder": LADDER, "recall": True})
    add(env, "T1")
    ctl.tick()
    assert [m for m, _ in seen] == ["haiku"] and task(env, "T1")["model"] == "haiku"
    deliver(env, "T1", name="outside.md")                                     # out of scope: refused
    ctl.tick()
    t = task(env, "T1")
    assert [m for m, _ in seen] == ["haiku", "sonnet"] and t["models"] == ["haiku", "sonnet"] and "sent back" in t["model_why"]
    events = [json.loads(x) for x in (env["p"].state / "events.jsonl").read_text().splitlines()]
    assert [e["detail"].split(":")[0] for e in events if e["event"] == "model"] == ["haiku", "sonnet"]
    [lesson] = memory.load(env["p"].state)
    assert (lesson["kind"], lesson["task"]) == ("refused", "T1") and "outside.md" in lesson["text"]
    assert "lesson of this project" not in seen[-1][1]                        # its own refusal already comes as feedback
    env["s"].add("T1b", "do the other half, also outside of it", [], ["T1*.txt.bak"], task(env, "T1")["digest"])
    (env["p"].state / "criteria/T1b").mkdir()
    for f in (env["p"].state / "criteria/T1").iterdir():
        (env["p"].state / "criteria/T1b" / f.name).write_bytes(f.read_bytes())
    ctl.tick()
    prompt = seen[-1][1]
    assert "lesson of this project, refused in earlier task T1" in prompt
    assert prompt.index("<<<DATA") < prompt.index("lesson of this project") < prompt.index("<<<END")


def test_off_by_default_the_worker_gets_no_model_and_no_lesson(env):
    memory.learn(env["p"].state, "refused", "T0", ["T1*.txt"], "do T1 differently")
    add(env, "T1")
    env["ctl"].tick()                                    # the plain fake agent accepts no `model` argument
    assert "model" not in task(env, "T1")
    assert "lesson" not in dict(env["w"].launched)["w-T1"][-1]


# ---- memory
def test_recall_finds_words_parts_of_names_and_paths(tmp_path):
    memory.learn(tmp_path, "refused", "A", ["src/parser.py"], "parse_header fails on an empty CRLF line")
    memory.learn(tmp_path, "changes", "B", ["src/cache.py"], "the cache key ignored the locale")
    memory.learn(tmp_path, "blocked", "C", ["web/**"], "npm is not installed here")
    find = lambda q, scope=(): [r["task"] for _, r in memory.search(memory.load(tmp_path), q, scope)]
    assert find("make the headerParser strict") == ["A"]                      # parts of an identifier
    assert find("zzz") == [] and find("zzz", ["src/cache.py"]) == ["B"]       # no shared word: the files alone
    assert find("parse the locale of a cache key")[0] == "B"
    assert memory.recall(tmp_path, "A", "parse header", ["src/parser.py"]) == []


def test_a_lesson_is_kept_once_without_secrets_and_can_be_forgotten(tmp_path):
    lid = memory.learn(tmp_path, "refused", "A", ["a"], "failed with ghp_" + "a" * 36)
    assert lid and memory.learn(tmp_path, "refused", "B", ["a"], "failed with ghp_" + "a" * 36) is None
    assert "ghp_" not in (tmp_path / memory.FILE).read_text()
    with open(tmp_path / memory.FILE, "a") as f:
        f.write('{"id": "torn')
    other = memory.learn(tmp_path, "blocked", "C", ["b"], "after a torn line")
    assert [r["id"] for r in memory.load(tmp_path)] == [lid, other]
    memory.forget(tmp_path, lid)
    assert [r["id"] for r in memory.load(tmp_path)] == [other]
    with pytest.raises(ValueError):
        memory.forget(tmp_path, lid)


def test_lessons_never_crowd_out_what_is_mandatory(tmp_path):
    store = context.ContextStore(tmp_path, "p", {})
    t = {"id": "T1", "prompt": "x", "scope": ["a"], "criteria": "c", "deps": []}
    plain = context.resolve("w-T1", store, t, [], None, [])
    full = context.resolve("w-T1", store, t, [], None, [], lessons=["y" * 400], budget=plain.mandatory_bytes + 50)
    assert full.mandatory_bytes == plain.mandatory_bytes and "yyy" not in full.text


def test_printed_lessons_cannot_drive_the_terminal(env, monkeypatch, capsys):
    memory.learn(env["p"].state, "refused", "A", ["a"], "x\x1b]0;owned\x07 \u202e y")
    monkeypatch.chdir(env["p"].repo)
    assert cli.run(cli.parser().parse_args(["memory", "list"])) == 0
    out = capsys.readouterr().out
    assert "owned" in out and "\x1b" not in out and "\u202e" not in out


def test_the_commands(env, monkeypatch, capsys):
    monkeypatch.chdir(env["p"].repo)
    run = lambda *a: cli.run(cli.parser().parse_args(a))
    policy.set_value(env["p"].state, "api_model", "haiku")
    run("adaptive", "ladder", "haiku", "sonnet"); run("adaptive", "recall", "on")
    assert "never used" in capsys.readouterr().out
    assert adaptive.load(env["p"].state) == {"ladder": ["haiku", "sonnet"], "recall": True}
    assert cli.build(env["p"], cli.settings(env["p"])).adapts()["ladder"] == ["haiku"]
    monkeypatch.setenv("DTE_UNIT", "w-T1")
    for command in (("adaptive", "ladder", "opus"), ("memory", "forget", "x")):
        with pytest.raises(cli.Stop, match="operator"):
            run(*command)
