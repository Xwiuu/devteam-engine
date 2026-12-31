"""S12: a technical question becomes lines of research, checked findings and a recommendation, on the mission machinery.
CTO, PE and workers are SIMULATED; every file they write is untrusted. The sandbox test uses REAL bubblewrap."""
import json, os, shutil, socket, subprocess, sys
from pathlib import Path

import pytest

from dte import cli, context, delivery, mission, policy, research, research_check, sandbox
from dte.project import Project
from test_core import git, make_repo
from test_s09_sandbox import needs
from test_s11_mission import SPEC, drive as build, step, team  # noqa: F401  (fixture)

FILE = {"kind": "file", "path": "test_ok.py", "quote": "def test_ok():\n    assert True"}
RUN = {"kind": "experiment", "run": "python3 -c 'print(6 * 7)'", "stdout": "42"}
SOURCE = {"kind": "source", "ref": "https://example.org/paper"}


def claim(cid, *evidence, text="it holds"):
    return {"id": cid, "claim": text, "confidence": "high", "evidence": list(evidence)}


def found(*claims):
    return {"claims": list(claims)}


@pytest.fixture
def lab(team):
    """The same team, asked a question instead of a change."""
    (team["p"].state / "mission.json").unlink(); shutil.rmtree(team["p"].state / "missions")
    mission.submit(team["p"], team["s"], "should we use\nthe thing?", kind="research")
    team["w"].script.update({"plan.json": [{"tasks": [{"id": "a", "text": "read the code"},
                                                      {"id": "b", "text": "measure it", "deps": ["a"], "priority": 2}]}],
                             "decision.json": [{"decision": "ADOPT", "note": "the evidence holds", "claims": ["a.C1", "b.C1"]}]})
    team["findings"] = {"a": found(claim("C1", FILE)), "b": found(claim("C1", RUN), claim("C2", SOURCE, text="others use it"))}
    return team


def deliver(t, tid, findings, plant=lambda tree, where: None):
    tree, where = t["p"].state / "worktrees" / tid, f"research/M1/{tid.split('-')[1]}"
    (tree / where).mkdir(parents=True, exist_ok=True)
    text = findings if isinstance(findings, str) else json.dumps(findings)
    (tree / where / "findings.json").write_text(text)
    plant(tree, tree / where)
    git(tree, "add", "-A"); git(tree, "commit", "-qm", tid)
    (t["s"].outbox(tid) / "handoff.json").write_text(json.dumps({"commit": git(tree, "rev-parse", "HEAD"), "summary": "found"}))


def drive(t, ticks=40, plant=lambda tree, where: None):
    for _ in range(ticks):
        t["ctl"].tick()
        for tid, x in t["s"].load()["tasks"].items():
            if x["task"] == "RUNNING" and x["delivery"] == "NONE" and f"w-{tid}" in t["w"].live \
                    and not (t["s"].outbox(tid) / "handoff.json").exists():
                deliver(t, tid, t["findings"][tid.split("-")[1]], plant)
        if mission.load(t["p"].state)["phase"] in ("DONE", "BLOCKED", "WAITING_OWNER"):
            break
    return mission.load(t["p"].state)


def refusal(t, tid="M1-a", plant=lambda tree, where: None):
    """What the controller answered to the first delivery of `tid`."""
    for _ in range(12):
        t["ctl"].tick()
        x = t["s"].load()["tasks"].get(tid)
        if x and x["refusals"]:
            assert x["delivery"] != "INTEGRATED"
            return x["feedback"]
        if x and x["task"] == "RUNNING" and x["delivery"] == "NONE" and not (t["s"].outbox(tid) / "handoff.json").exists():
            deliver(t, tid, t["findings"]["a"], plant)
    raise AssertionError(f"never refused: {t['s'].load()['tasks']}")


def test_a_question_becomes_checked_claims_and_a_recommendation(lab):
    p, w = lab["p"], lab["w"]
    m = drive(lab)
    assert m["phase"] == "DONE", m
    assert [n for n, _, _ in w.prompts] == ["CTO", "PE", "CTO"] and len(w.asked) == 2         # each line reviewed
    assert {k: g["state"] for k, g in m["gates"].items()} == {"DEVOPS": "PASS", "QA": "PASS", "SECURITY": "PASS"}
    tasks = lab["s"].load()["tasks"]
    assert tasks["M1-a"]["scope"] == ["research/M1/a/**"] and tasks["M1-b"]["deps"] == ["M1-a"]
    gates = tasks["M1-b"]["quality"]["gates"]
    assert {k: g["state"] for k, g in gates.items()} == {"SCOPE": "PASS", "ACCEPTANCE": "PASS", "QA": "PASS",
                                                         "TDD": "NOT_APPLICABLE", "REGRESSION": "PASS", "REVIEW": "PASS"}
    assert git(p.repo, "diff", "--name-only", m["base"], m["sha"]).split() == [f"research/M1/{x}/findings.json" for x in "ab"]
    assert m["decision"]["decision"] == "ADOPT" and m["decision"]["sha"] == m["sha"]
    assert [c["state"] for c in m["decision"]["claims"]] == ["VERIFIED", "VERIFIED"]
    final = w.prompts[-1][2]
    assert "b.C2 [UNVERIFIED" in final and "a.C1 [VERIFIED" in final and "<<<DATA" in final
    shown = mission.report(p, tasks)
    assert "research mission M1 [DONE]" in shown and "a.C1 [VERIFIED" in shown and "ONLY" not in shown


def test_the_recommendation_is_kept_as_information_that_later_missions_see(lab):
    drive(lab)
    records = lab["ctl"].context_store()
    kept, rejected = records.load()
    assert rejected == [] and [(r["id"], r["trust"], r["category"]) for r in kept] == [("research-M1", "external", "experimental")]
    assert "ADOPT" in kept[0]["title"] and "\n" not in kept[0]["title"] and "the evidence holds" in kept[0]["body"]
    mission.submit(lab["p"], lab["s"], "now build it")
    lab["w"].script.update({"spec.json": [SPEC], "plan.json": [{"tasks": [step("z")]}],
                            "decision.json": [{"decision": "GO", "note": "ok"}]})
    git(lab["p"].repo, "commit", "-q", "--allow-empty", "-m", "x"); lab["ctl"].sync()
    m = build(lab)
    assert m["phase"] == "DONE" and "the evidence holds" in lab["w"].prompts[3][2], m
    worker = next(a[-1] for n, a in lab["w"].launched if n == "w-M2-z")
    assert "research-M1 [experimental, external]" in worker


def test_a_crash_before_the_record_is_registered_does_not_lose_or_repeat_it(lab, monkeypatch):
    real, calls = context.ContextStore.add, []

    def dies_once(self, *a, **k):
        real(self, *a, **k)
        if not calls:
            calls.append(1); raise KeyboardInterrupt
    monkeypatch.setattr(context.ContextStore, "add", dies_once)
    with pytest.raises(KeyboardInterrupt):
        drive(lab)
    assert drive(lab)["phase"] == "DONE" and len(lab["ctl"].context_store().load()[0]) == 1


def test_findings_do_not_bind_what_later_missions_change(lab):
    drive(lab)
    repo = lab["p"].repo
    (repo / "test_ok.py").write_text("def test_other():\n    assert True\n"); git(repo, "commit", "-qam", "changed")
    lab["ctl"].sync()
    mission.submit(lab["p"], lab["s"], "build")
    lab["w"].script.update({"spec.json": [SPEC], "plan.json": [{"tasks": [step("y"), step("z", ["y"])]}],
                            "decision.json": [{"decision": "GO", "note": "ok"}]})
    assert build(lab)["phase"] == "DONE"
    assert [r[0] for r in lab["ctl"].regressions("M2-z")] == ["M2-y"]           # code tasks still bind each other
    assert [r[0] for r in lab["ctl"].regressions("M1-b")] == ["M1-a", "M2-y", "M2-z"]


@pytest.mark.parametrize("evidence,why", [
    ({**FILE, "quote": "def test_never_written"}, "quote is not in"),
    ({**FILE, "path": "absent.py"}, "cannot be used"),
    ({**FILE, "path": "../repo/test_ok.py"}, "inside the repository"),
    ({**FILE, "path": "/etc/passwd", "quote": "root"}, "inside the repository"),
    ({**FILE, "path": ".git/config", "quote": "core"}, "inside the repository"),
    ({"kind": "file", "path": "research/M1/a/findings.json", "quote": "claims"}, "not evidence for findings"),
    ({**RUN, "stdout": "43"}, "does not reproduce"),
    ({"kind": "experiment", "run": "false"}, "does not reproduce"),
    ({"kind": "experiment", "run": "kill -9 $PPID"}, "C1"),
])
def test_evidence_that_does_not_hold_refuses_the_delivery(lab, evidence, why):
    lab["findings"]["a"] = found(claim("C1", SOURCE, evidence))
    assert why in refusal(lab)


@pytest.mark.parametrize("findings,why", [
    ("not json", "Expecting value"),
    ({"claims": []}, "1 to"),
    ({**found(claim("C1", FILE)), "approved": True}, "document"),
    (found({**claim("C1", FILE), "state": "VERIFIED"}), "claim fields"),
    (found(claim("C1", FILE), claim("C1", FILE)), "twice"),
    (found({**claim("C1", FILE), "confidence": "certain"}), "confidence"),
    (found(claim("C1")), "evidence is a list"),
    (found(claim("C1", {"kind": "trust me", "ref": "x"})), "kind"),
    (found(claim("C1", {**RUN, "exit": True})), "exit is a number"),
    (found(claim("C1", {**SOURCE, "verified": True})), "source evidence has"),
    (found(claim("C1", FILE, text="fine\x1b[2J")), "control characters"),
    (found(claim("C1", FILE, text="x" * 401)), "400"),
    (found(*(claim(f"C{i}", FILE) for i in range(11))), "1 to"),
    (json.dumps(found(claim("C1", FILE))) + " " * research_check.MAX_BYTES, "regular file of up to"),
])
def test_malformed_or_oversized_findings_are_refused(lab, findings, why):
    lab["findings"]["a"] = findings
    assert why in refusal(lab)


def _link_findings(tree, where):
    (where / "real.json").write_text((where / "findings.json").read_text())
    (where / "findings.json").unlink(); (where / "findings.json").symlink_to("real.json")


def _link_directory(tree, where):
    (where / "out").symlink_to("/etc")


def _link_line(tree, where):
    shutil.move(where, where.parent / "other"); where.symlink_to("other")


def _named_like_a_test(tree, where):
    (where / "test_ok.py").write_text("raise SystemExit")


def _product_code(tree, where):
    (tree / "a.txt").write_text("changed")


@pytest.mark.parametrize("plant,why", [
    (_link_findings, "link"), (_link_directory, "link"), (_link_line, "outside scope"), (_named_like_a_test, "project test"),
    (_product_code, "outside scope"),
])
def test_a_line_delivers_only_plain_files_in_its_own_directory(lab, plant, why):
    assert why in refusal(lab, plant=plant)


def test_file_evidence_is_never_read_through_a_link(tmp_path):
    (tmp_path / "in").mkdir(); (tmp_path / "secret").write_text("SECRET"); (tmp_path / "in/l").symlink_to("../secret")
    (tmp_path / "in/d").symlink_to("..")
    for path in ("l", "d/secret"):
        bad = research_check.quoted(tmp_path / "in", [claim("C1", {"kind": "file", "path": path, "quote": "SECRET"})])
        assert "through a link" in bad[0]


@pytest.mark.parametrize("extra,why", [
    ({"scope": ["**"]}, "fields"), ({"contract": step("a")["contract"]}, "fields"), ({"accept": "true"}, "fields"),
    ({"gate": ["/etc/passwd"]}, "fields"), ({"text": " "}, "text"), ({"deps": ["nope"]}, "unknown dependencies"),
])
def test_the_plan_cannot_choose_scope_or_criteria(lab, extra, why):
    lab["w"].script["plan.json"] = [{"tasks": [{"id": "a", "text": "look", **extra}]}] * 3
    m = drive(lab)
    assert m["phase"] == "BLOCKED" and why in m["why"] and lab["s"].load()["tasks"] == {}, m


def test_a_source_alone_is_never_shown_as_verified(lab):
    lab["w"].script["decision.json"] = [{"decision": "REJECT", "note": "hearsay", "claims": ["b.C2"]}]
    m = drive(lab)
    assert m["phase"] == "DONE" and m["decision"]["claims"][0]["state"] == "UNVERIFIED"
    shown = mission.report(lab["p"], lab["s"].load()["tasks"])
    assert "ONLY UNVERIFIED" in shown and "b.C2 [UNVERIFIED" in shown
    assert "ONLY UNVERIFIED" in lab["ctl"].context_store().load()[0][0]["body"]


@pytest.mark.parametrize("reply,why", [
    ({"decision": "ADOPT", "note": "n", "claims": ["a.C9"]}, "unknown claims"),
    ({"decision": "ADOPT", "note": "n", "claims": []}, "names the claims"),
    ({"decision": "GO", "note": "n", "claims": ["a.C1"]}, "ADOPT or REJECT"),
    ({"decision": "ADOPT", "note": "n", "claims": ["a.C1"], "sha": "0" * 40}, "sha"),
])
def test_a_recommendation_that_does_not_stand_on_the_findings_is_refused(lab, reply, why):
    lab["w"].script["decision.json"] = [reply, reply]
    m = drive(lab)
    assert m["phase"] == "BLOCKED" and why in m["why"] and not m.get("decision"), m
    assert lab["ctl"].context_store().load()[0] == []


def test_more_evidence_is_an_answer_without_claims(lab):
    lab["w"].script["decision.json"] = [{"decision": "MORE_EVIDENCE", "note": "too thin"}]
    assert drive(lab)["phase"] == "DONE" and "no claim" in mission.report(lab["p"], lab["s"].load()["tasks"])


def test_a_build_mission_is_unchanged_also_when_its_file_has_no_kind(team):
    m = mission.load(team["p"].state)
    assert m.pop("kind") == "build"
    mission.save(team["p"].state, m)
    m = build(team)
    assert m["phase"] == "DONE" and m["decision"].keys() == {"decision", "note", "sha", "by", "acceptance", "requirements", "settled"}
    assert not any("research" in text.lower() for _, _, text in team["w"].prompts)
    assert team["ctl"].context_store().load()[0] == [] and mission.report(team["p"], team["s"].load()["tasks"]).startswith("mission M1")


def test_the_command_records_a_research_mission_and_is_the_operators(tmp_path, monkeypatch):
    from test_s08_profiles import cli as run_cli
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    repo = make_repo(tmp_path / "repo")
    (repo / "setup.py").write_text(""); git(repo, "add", "-A"); git(repo, "commit", "-qm", "p")
    for unit in ("CTO", "PE", "w-T1"):
        out = run_cli(tmp_path, "research", "why?", DTE_UNIT=unit)
        assert out.returncode == 1 and "operator" in out.stderr
    out = run_cli(tmp_path, "research", "why?")
    assert out.returncode == 1 and "dte trust" in out.stderr
    assert run_cli(tmp_path, "trust").returncode == 0
    assert run_cli(tmp_path, "research", "why?", "--no-start").returncode == 0
    assert mission.load(Project.open(repo).state)["kind"] == "research"
    assert "research mission M1 [SPEC]" in run_cli(tmp_path, "progress").stdout


# ---- the verifier itself
FORGE = ("import os\np = os.getppid()\n"
         "for name in ('fd/1', 'fd/2', 'mem'):\n"
         "    try:\n        open(f'/proc/{p}/{name}', 'r+b' if name == 'mem' else 'wb').close(); print('OPENED', name)\n"
         "    except OSError:\n        pass\n")


def _line(repo, *claims, files=()):
    where = repo / "research/M1/a"; where.mkdir(parents=True)
    (where / "findings.json").write_text(json.dumps(found(*claims)))
    for name, text in files:
        (where / name).write_text(text)
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "line")
    return git(repo, "rev-parse", "HEAD")


def test_an_experiment_cannot_reach_the_verifier_or_another_experiment(tmp_path):
    repo = make_repo(tmp_path / "repo")
    leave = {"kind": "experiment", "run": "echo planted > planted; echo planted > a.txt; env | grep -c 'DTE_[CR]'", "exit": 1, "stdout": "0"}
    look = {"kind": "experiment", "run": "test ! -e planted && ! grep -q planted a.txt"}
    forge = {"kind": "experiment", "run": "exec python3 research/M1/a/forge.py", "stdout": ""}
    _line(repo, claim("C1", leave, look, forge), files=[("forge.py", FORGE), ("json.py", "raise SystemExit(0)")])
    out = subprocess.run([sys.executable, "-I", str(research.CHECK), "experiments", "research/M1/a"], cwd=repo,
                         capture_output=True, text=True, timeout=60, env={**os.environ, "DTE_CRITERIA": "c", "DTE_REPORT": "r"})
    assert (out.returncode, out.stdout) == (0, ""), out.stdout + out.stderr
    assert git(repo, "status", "--porcelain") == ""


@needs
def test_the_verifier_runs_in_the_real_sandbox_without_network(tmp_path, monkeypatch):
    home = tmp_path / "home"; (home / ".ssh").mkdir(parents=True); (home / ".ssh/key").write_text("FAKE-KEY")
    monkeypatch.setenv("HOME", str(home)); monkeypatch.setenv("XDG_STATE_HOME", str(home / ".local/state"))
    repo = make_repo(home / "repo")
    server = socket.socket(); server.bind(("127.0.0.1", 0)); server.listen()
    dial = f"import socket; socket.create_connection(('127.0.0.1', {server.getsockname()[1]}), 2)"
    confined = {"kind": "experiment", "exit": 1, "run": f"cat {home}/.ssh/key || python3 -c \"{dial}\""}
    good = _line(repo, claim("C1", {**FILE, "path": "a.txt", "quote": str(repo)}, RUN, confined))
    p = Project.init(repo)
    box = sandbox.Sandbox(p, {**policy.DEFAULTS, "memory_max_mib": 0, "tasks_max": 0})
    cli.register(p, [{"id": "M1-a", "deps": [], "priority": 0, **research.line("M1", "a", "look", [])}])

    def accept(sha):
        tree = p.state / "verify/v"; tree.parent.mkdir(exist_ok=True)
        git(repo, "worktree", "add", "-q", "--detach", str(tree), sha)
        try:
            return delivery.accept(tree, p.state / "criteria/M1-a", sha, box, 60, p.id)
        finally:
            git(repo, "worktree", "remove", "--force", str(tree))
    evidence = accept(good)
    assert evidence["tests"] == 1 and [c["state"] for c in evidence["criteria"]] == ["PASS"]
    (repo / "research/M1/a/findings.json").write_text(json.dumps(found(claim("C1", {**confined, "exit": 0}))))
    git(repo, "commit", "-qam", "it says the network is there")
    with pytest.raises(delivery.Refused, match="does not reproduce"):
        accept(git(repo, "rev-parse", "HEAD"))
    server.close()
