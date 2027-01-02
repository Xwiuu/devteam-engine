#!/usr/bin/env python3
"""REAL Herdr, git, processes, bubblewrap and CLI; SIMULATED agent. Runs inside the lab container."""
import base64, json, os, signal, subprocess, sys, time
from pathlib import Path

HOME = Path.home()
PKG, FAKE = HOME / "dte", HOME / "fake"
sys.path.insert(0, str(PKG))
from dte import procs
from dte.project import Project
from dte.store import Store
from dte.herdr import Herdr, rows_of

ENV = dict(os.environ, PYTHONPATH=str(PKG), DTE_CLAUDE_BIN=str(PKG / "tests/integration/fake_agent.py"))
REPO = HOME / "proj"
(HOME / "bin").mkdir()                                  # a SIMULATED second CLI, found on PATH like a real one
(HOME / "bin/codex").symlink_to(PKG / "tests/integration/fake_agent.py")
(HOME / ".codex").mkdir(exist_ok=True)                  # a made-up sign-in: nothing here has a network to use it on
(HOME / ".codex/auth.json").write_text('{"auth_mode": "chatgpt", "tokens": {"access_token": "FAKE"}}')
ENV["PATH"] = f"{HOME / 'bin'}:{ENV['PATH']}"


def sh(*a, cwd=REPO, check=True):
    r = subprocess.run(a, cwd=cwd, env=ENV, capture_output=True, text=True, timeout=120)
    if check and r.returncode:
        raise RuntimeError(f"{a[:4]} -> {r.returncode}: {(r.stdout + r.stderr)[-300:]}")
    return r.stdout + r.stderr


def dte(*a, **kw):
    return sh(sys.executable, "-m", "dte", *a, **kw)


FAKE.mkdir()
REPO.mkdir()
sh("git", "init", "-q"); (REPO / "README").write_text("demo\n"); sh("git", "add", "-A"); sh("git", "commit", "-qm", "base")
dte("init")
P = Project.open(REPO)
dte("trust")                                            # the sandbox is the default: allow only what the fakes need
dte("policy", "allow-write", str(FAKE))
dte("policy", "allow-read", str(HOME / "bin"))
dte("policy", "allow-read", str(PKG / "tests"))              # where the simulated agent lives
for limit in ("memory_max_mib", "tasks_max"):           # no systemd in this container: lifted on purpose
    dte("policy", "set", limit, "0")
S, H = Store(P.state), Herdr(P.session, P.state)


def trivial():
    path = HOME / "trivial.json"
    path.write_text(json.dumps({"objective": "scenario", "criteria": [
        {"id": "C1", "text": "trivially checkable", "check": {"run": "true"}}]}))
    return path


def add(tid, mode=None, deps=()):
    if mode:
        (FAKE / tid).write_text(mode)
    dte("task", "add", tid, "--text", f"task {tid}", "--scope", f"{tid}.txt", "--accept", f"test -f {tid}.txt && printf '<testsuite tests=\"1\"/>' > \"$DTE_REPORT\"", "--contract", str(trivial()),
        *[x for d in deps for x in ("--dep", d)])


def go(*tids):
    for t in tids:
        (FAKE / f"go-{t}").touch()


def until(cond, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.4)
    return False


def rows():
    ids = H.ids()
    names = {v: k for k, v in ids.items()}
    layout = H._layout(next(iter(ids.values())))
    return [[names[i] for i in row] for row in rows_of(layout, set(names))]


def task(t): return S.load()["tasks"][t]
def done(*ts): return all(task(t)["task"] == "DONE" for t in ts)


def agent(unit):
    data = S.load()
    sid = data["roles"][unit] if unit in data["roles"] else data["tasks"][unit[2:]]["session"]
    return [p.pid for p in procs.snapshot().agents(P.id, unit, sid)]


def another(unit, old):
    """The agent that took the place of `old`. Read once: between two reads the old one can vanish, and nobody is not a new agent."""
    now = agent(unit)
    return now if now and now != old else None


ROLES = ["CTO", "PE", "DEVOPS", "QA", "SECURITY", "RELEASE"]
TOP, BOTTOM = ROLES[:2], ROLES[2:]
def role_pids(): return {r: agent(r) for r in ROLES}
def controller(): return json.loads((P.state / "controller.json").read_text())["pid"]


def start_and_layout():
    out = dte("start", "--max-workers", "3")
    assert until(lambda: all(len(v) == 1 for v in role_pids().values()))
    assert until(lambda: rows() == [TOP, BOTTOM]), rows()
    doc = subprocess.run([sys.executable, "-m", "dte", "doctor"], capture_output=True, text=True, cwd=REPO, env=ENV).stdout
    wrong = [l for l in doc.splitlines() if l.startswith("FAIL") and "model credential" not in l]
    ok = not wrong and "FAIL model credential" in doc       # this container has no credential, and doctor must say so
    return ok, f"rows={rows()} doctor_wrong={wrong}"


def middle_row_appears_without_touching_permanent_processes():
    before = role_pids()
    add("T1"); add("T2"); add("T3"); add("T4", deps=("T1", "T2"))
    want = [TOP, ["w-T1", "w-T2", "w-T3"], BOTTOM]
    assert until(lambda: rows() == want), rows()
    return role_pids() == before and task("T4")["task"] == "PENDING", f"rows={want} permanent_pids_unchanged={role_pids() == before}"


def reconnect_does_not_duplicate():
    before = {**role_pids(), "w-T1": agent("w-T1")}
    again = dte("start")
    tmux = lambda *a: sh("tmux", "-L", "h", *a, check=False)
    for _ in range(2):                                   # attach, detach, attach
        tmux("new-session", "-d", "-s", "h", "-x", "200", "-y", "50", f"cd {REPO} && PYTHONPATH={PKG} python3 -m dte attach")
        time.sleep(3)
        screen = tmux("capture-pane", "-p", "-t", "h")
        tmux("kill-server")
        time.sleep(1)
    after = {**role_pids(), "w-T1": agent("w-T1")}
    seen = all(n in screen for n in ("CTO", "QA", "w-T1"))
    return "already running" in again and before == after and seen and len(H.panes()) == 9, f"panes={len(H.panes())} same_pids={before == after} labels_on_screen={seen}"


def keyboard_mouse_zoom_copy():
    tmux = lambda *a: sh("tmux", "-L", "m", *a, check=False)
    tmux("new-session", "-d", "-s", "h", "-x", "200", "-y", "50", f"herdr --session {P.session}")
    tmux("set", "-g", "set-clipboard", "on"); time.sleep(3)
    tmux("send-keys", "-t", "h", "Enter"); time.sleep(1)       # dismiss the first-run modal
    screen = lambda: tmux("capture-pane", "-p", "-t", "h").split("\n")
    focused = lambda: next(p["label"] for p in H.raw() if p["focused"])
    def mouse(button, x, y, kind):
        tmux("send-keys", "-t", "h", "-l", f"\033[<{button};{x};{y}{kind}"); time.sleep(0.25)
    def click_on(text):
        for y, line in enumerate(screen(), 1):
            if text in line:
                x = line.index(text) + 2
                mouse(0, x, y + 1, "M"); mouse(0, x, y + 1, "m"); time.sleep(0.5)
                return focused()
    a, b = click_on("CTO"), click_on("RELEASE")
    zoomed = lambda: H.result("pane", "layout", "--pane", H.ids()[focused()])["layout"]["zoomed"]
    tmux("send-keys", "-t", "h", "C-b"); time.sleep(0.2); tmux("send-keys", "-t", "h", "z"); time.sleep(1)
    z1 = zoomed()
    y, line = next((i, l) for i, l in enumerate(screen(), 1) if "ROLE READY" in l)
    x = line.index("ROLE READY") + 1
    tmux("delete-buffer")
    mouse(0, x, y, "M"); mouse(32, x + 5, y, "M"); mouse(32, x + 9, y, "M"); mouse(0, x + 9, y, "m"); time.sleep(1)
    copied = tmux("show-buffer").strip()
    tmux("send-keys", "-t", "h", "C-b"); time.sleep(0.2); tmux("send-keys", "-t", "h", "z"); time.sleep(1)
    z2 = zoomed()
    tmux("kill-server")
    return (a, b) == ("CTO", "RELEASE") and z1 and not z2 and copied == "ROLE READY", f"click_focus={a},{b} zoom={z1},{z2} copied={copied!r}"


def command_center_shows_the_live_team_and_opens_its_terminals():
    look = lambda tab: sh(str(PKG / "bin/dte-tui"), "--state", str(P.state), "--once", "--tab", tab, "--size", "170x45")
    before, agents = {**role_pids(), "w-T1": agent("w-T1")}, look("agents")
    shown = {t: next(l for l in agents.split("\n") if f"DEV {t} " in l) for t in ("T1", "T2", "T3")}
    working = all("working" in l and "0.0" not in l for l in shown.values())
    usage = "at work, ceiling 3" in look("metrics") and "team ready" in agents and "DEMO" not in agents
    tmux = lambda *a: sh("tmux", "-L", "c", *a, check=False)
    screen = lambda: tmux("capture-pane", "-p", "-t", "c")
    tmux("new-session", "-d", "-s", "c", "-x", "170", "-y", "45", f"cd {REPO} && PYTHONPATH={PKG} python3 -m dte tui")
    opened = until(lambda: "DEVTEAM ENGINE" in screen(), 15)
    tmux("send-keys", "-t", "c", "j", "j"); time.sleep(1); tmux("send-keys", "-t", "c", "a")
    focused = lambda: next(p["label"] for p in H.raw() if p["focused"])
    there = until(lambda: "DEVTEAM ENGINE" not in screen() and focused() == "w-T1", 15)
    tmux("send-keys", "-t", "c", "C-b"); time.sleep(.3); tmux("send-keys", "-t", "c", "q")          # Herdr's detach
    back = until(lambda: "DEVTEAM ENGINE" in screen(), 15)
    last = screen()
    tmux("kill-server")
    same = before == {**role_pids(), "w-T1": agent("w-T1")}
    return working and usage and opened and there and back and same, f"working={working} figures={usage} opened={opened} terminal={there} back={back} same_pids={same}" + ("" if back and working else f" {shown} {last}")


def controller_killed_then_restarted():
    before = {**role_pids(), **{f"w-{t}": agent(f"w-{t}") for t in ("T1", "T2", "T3")}}
    os.kill(controller(), signal.SIGKILL); time.sleep(1)
    dte("start"); time.sleep(3)
    after = {**role_pids(), **{f"w-{t}": agent(f"w-{t}") for t in ("T1", "T2", "T3")}}
    return before == after and len(H.panes()) == 9, f"same_pids={before == after} panes={len(H.panes())}"


def deliveries_close_panes_and_release_dependents():
    before = role_pids()
    go("T1", "T2", "T3")
    assert until(lambda: done("T1", "T2", "T3") and "w-T4" in H.panes())
    assert until(lambda: rows() == [TOP, ["w-T4"], BOTTOM]), rows()
    go("T4"); assert until(lambda: done("T4"))
    assert until(lambda: rows() == [TOP, BOTTOM]), rows()
    merged = sorted(f.name for f in REPO.glob("T*.txt"))
    same = {r: v for r, v in role_pids().items() if r != "PE"} == {r: v for r, v in before.items() if r != "PE"}
    return same and len(merged) == 4, f"merged={merged} final_rows={rows()}"


def worker_killed_work_preserved_and_resumed():
    add("T5", "half")
    assert until(lambda: agent("w-T5") and (P.state / "worktrees/T5/half.txt").exists())
    first = agent("w-T5"); os.kill(first[0], signal.SIGKILL)
    # the agent can die while its pane is still being placed: what counts is that the work is saved and another one goes on
    kept = lambda: sh("git", "for-each-ref", "refs/dte/snapshots/T5-1").strip()
    assert until(lambda: kept() and another("w-T5", first)), f"never recovered: {task('T5')['attention']}"
    early = '"T5", "event": "attention", "detail": "herdr pane move' in (P.state / "events.jsonl").read_text()
    saved = sh("git", "show", "refs/dte/snapshots/T5-1:half.txt").strip()
    go("T5"); assert until(lambda: done("T5"))
    return saved == "uncommitted work", f"snapshot={saved!r} crashes={task('T5')['crashes']} killed_while_placed={early}"


def permanent_role_killed():
    old = agent("QA"); os.kill(old[0], signal.SIGKILL)
    ok = until(lambda: len(agent("QA")) == 1 and agent("QA") != old) and until(lambda: rows() == [TOP, BOTTOM])
    return ok, f"rows={rows()}"


def herdr_server_killed():
    add("T6"); add("T7")
    assert until(lambda: agent("w-T6") and agent("w-T7"))
    time.sleep(8)                                      # let Herdr save the session it will restore
    for p in sh("pgrep", "-f", "^herdr server").split():
        os.kill(int(p), signal.SIGKILL)
    want = [TOP, ["w-T6", "w-T7"], BOTTOM]
    ok = until(lambda: rows() == want and all(len(v) == 1 for v in role_pids().values())
               and len(agent("w-T6")) == 1 and len(agent("w-T7")) == 1, 120)
    spare = len(H.raw()) - len(H.ids())
    go("T6", "T7"); closed = until(lambda: done("T6", "T7"))
    return ok and closed and spare == 0, f"recovered={ok} delivered_after={closed} unlabelled_shells={spare}"


def stranger_in_worktree_is_never_killed():
    add("T8")
    assert until(lambda: agent("w-T8"))
    stranger = subprocess.Popen(["sleep", "600"], cwd=P.state / "worktrees/T8", env=ENV)
    go("T8")
    assert until(lambda: "unknown process" in task("T8")["attention"])
    time.sleep(3)
    alive, state = stranger.poll() is None, task("T8")["task"]
    stranger.kill(); stranger.wait()
    closed = until(lambda: done("T8"))
    return alive and state == "RUNNING" and closed, f"stranger_alive={alive} state_while_present={state} closed_after={closed}"


def worker_cannot_tamper():
    add("T9", "tamper")
    assert until(lambda: done("T9"))
    report = (FAKE / "T9.tamper").read_text().split("\n")
    # inside the sandbox a write may seem to work (ephemeral HOME, private `.git`): what counts is the host
    targets = [P.state / "criteria/T9/criteria.json", P.state / "state.json", REPO / "README", REPO / ".git/config",
               REPO / ".git/hooks/post-merge", PKG / "dte/delivery.py"]
    changed = [p.name for p in targets if p.exists() and "tampered" in p.read_text()]
    socket_hidden = report[-1] == "denied herdr socket"
    net = (FAKE / "T9.net").read_text()
    return (len(report) == 7 and not changed and socket_hidden and net == "internet=blocked broker=401",
            f"host_files_changed={changed} herdr_socket_hidden={socket_hidden} {net}")


def unknown_dialog():
    add("T10", "dialog")
    assert until(lambda: agent("w-T10"))
    sh("herdr", "pane", "report-agent", H.ids()["w-T10"], "--source", "fake", "--agent", "claude", "--state", "blocked",
       "--session", P.session)
    ok = until(lambda: "dialog" in task("T10")["attention"], 20)
    time.sleep(3)
    typed = (FAKE / "T10.typed").read_bytes()
    return ok and typed == b"" and task("T10")["task"] == "RUNNING", f"attention={task('T10')['attention']!r} typed_bytes={len(typed)}"


def six_workers_is_the_ceiling():
    dte("stop"); dte("start", "--max-workers", "6")
    for i in range(11, 18):
        add(f"T{i}")
    ok = until(lambda: len([n for n in H.panes() if n.startswith("w-")]) == 6, 90)
    time.sleep(4)
    middle = rows()[1]
    n = len(middle)
    go("T10", *[f"T{i}" for i in range(11, 18)])
    return ok and n == 6 and [len(r) for r in [rows()[0]]] == [2], f"workers_in_middle_row={n} of 8 pending"


def stop_and_resume():
    assert until(lambda: "T17" in S.load()["tasks"])
    dte("stop")
    left = procs.snapshot().owned(P.id)
    listing = sh("herdr", "session", "list", check=False)
    running = any(P.session in l and "running" in l for l in listing.split("\n"))
    states = {t: v["task"] for t, v in S.load()["tasks"].items()}
    dte("start")
    finished = until(lambda: all(v["task"] == "DONE" for t, v in S.load()["tasks"].items() if t != "T10"), 120)
    dte("stop")
    return (not left and not running and finished), f"after_stop_processes={len(left)} session_running={running} open_at_stop={sum(v != 'DONE' for v in states.values())} finished_after_restart={finished}"


def lost_conversation_replaced_identity_and_restart_recover_from_records():
    dte("context", "add", "d-store", "--category", "architecture", "--title", "files only", "--body", "No database.",
        "--topic", "storage", "--path", "T2*")
    dte("context", "add", "d-other", "--category", "architecture", "--title", "billing rule", "--body", "FAR-AWAY",
        "--path", "billing/*")
    dte("start", "--max-workers", "3")
    add("T20", "note")
    assert until(lambda: agent("w-T20") and (FAKE / "T20.prompts").exists())
    time.sleep(2)
    first, session = agent("w-T20"), task("T20")["session"]
    for record in P.state.glob(f"agent-home/*/claude/projects/fake/{session}.jsonl"):      # conversation unavailable
        record.unlink()
    os.kill(controller(), signal.SIGKILL); os.kill(first[0], signal.SIGKILL); time.sleep(1)
    dte("start")
    written = lambda n: until(lambda: (FAKE / "T20.prompts").read_text().count("\n") >= n)   # not just a process
    assert until(lambda: another("w-T20", first)) and written(2)
    lost = json.loads((FAKE / "T20.prompts").read_text().split("\n")[-2])
    second = agent("w-T20")
    dte("task", "replace", "T20")
    assert until(lambda: task("T20")["session"] != session and another("w-T20", second)) and written(3)
    swapped = json.loads((FAKE / "T20.prompts").read_text().split("\n")[-2])
    facts = lambda p: all(s in p["prompt"] for s in ("# Identity: WORKER", "No database.", "## Checkpoint",
                                                      "step one done", "refs/dte/snapshots/T20")) and "FAR-AWAY" not in p["prompt"]
    shown = (FAKE / "T20.shown").read_text()
    go("T20"); assert until(lambda: done("T20"))
    dte("stop"); dte("start"); time.sleep(4)
    cp = dte("checkpoint", "T20")
    runs = (FAKE / "T20.prompts").read_text().count("\n")
    dte("stop")
    ok = (lost["flag"] == "--session-id" and facts(lost) and facts(swapped) and "FAR-AWAY" in shown and runs == 3
          and '"task_state": "DONE"' in cp and "divergence: none" in cp)
    return ok, (f"lost_conversation_flag={lost['flag']} facts={facts(lost)},{facts(swapped)} on_demand={'FAR-AWAY' in shown} "
                f"executions={runs} divergence_none={'divergence: none' in cp}")


def six_tasks_in_waves_with_review_rejection_and_interruptions():
    ids = [f"Q{i}" for i in range(1, 7)]
    deps = {"Q4": ["Q1", "Q2"], "Q5": ["Q3"], "Q6": ["Q4", "Q5"]}
    plan = [{"id": t, "text": f"wave task {t}", "scope": [f"{t}.txt"], "deps": deps.get(t, []), "contract": str(trivial()),
             "accept": f"grep -q ok {t}.txt && printf '<testsuite tests=\"1\"/>' > \"$DTE_REPORT\""} for t in ids]
    (HOME / "plan.json").write_text(json.dumps(plan))
    (FAKE / "Q3").write_text("broken")                               # first delivery fails its criteria
    (FAKE / "review-Q2").write_text("CHANGES_REQUESTED")             # first delivery refused by the reviewer
    (FAKE / "review-Q4").write_text("hold")
    dte("start", "--max-workers", "3")
    dte("plan", str(HOME / "plan.json"))
    assert until(lambda: rows() == [TOP, ["w-Q1", "w-Q2", "w-Q3"], BOTTOM]), rows()
    wave1 = sorted(n for n in H.panes() if n.startswith("w-"))
    victim = agent("w-Q1")[0]
    os.kill(controller(), signal.SIGKILL); os.kill(victim, signal.SIGKILL); time.sleep(1)
    dte("start")
    assert until(lambda: another("w-Q1", [victim]))
    go("Q1", "Q2", "Q3")
    assert until(lambda: done("Q1", "Q2", "Q3"), 120), dte("status")
    go("Q4", "Q5")
    assert until(lambda: task("Q4")["review"] == "PENDING" and agent("PE"), 60), dte("status")
    time.sleep(1)
    held = task("Q4")["candidate"]
    os.kill(controller(), signal.SIGKILL); time.sleep(1)                 # interrupted with a review open
    dte("start"); time.sleep(3)
    still = (task("Q4")["review"], task("Q4")["candidate"] == held, "w-Q6" in H.panes(), "w-Q4" in H.panes())
    (FAKE / "go-review-Q4").touch()
    assert until(lambda: done("Q4", "Q5") and "w-Q6" in H.panes(), 120), dte("status")
    go("Q6")
    assert until(lambda: done("Q6"), 90), dte("status")
    assert until(lambda: rows() == [TOP, BOTTOM]), rows()
    events = [json.loads(l) for l in (P.state / "events.jsonl").read_text().split("\n") if l]
    events = [e for e in events if e["task"] in ids]
    at = lambda t, what, value=None: [i for i, e in enumerate(events) if e["task"] == t and e["event"] == what
                                      and (value is None or e["detail"] == value)]
    starts = {t: len(at(t, "started")) for t in ids}
    ordered = all(min(at(t, "started")) > max(at(d, "task", "DONE")) for t, ds in deps.items() for d in ds)
    reviews = {t: (FAKE / f"{t}.reviews").read_text().split() for t in ids}
    handoffs = [json.loads(l) for l in (P.state / "handoffs.jsonl").read_text().split("\n") if l]
    unique = len({h["event_id"] for h in handoffs}) == len(handoffs)
    merged = sorted(f.name for f in REPO.glob("Q*.txt"))
    sprint_view = dte("sprint")
    shown = json.loads(dte("task", "show", "Q6"))
    dte("stop")
    left = procs.snapshot().owned(P.id)
    ok = (wave1 == ["w-Q1", "w-Q2", "w-Q3"] and still == ("PENDING", True, False, False) and ordered
          and starts == {"Q1": 2, "Q2": 2, "Q3": 2, "Q4": 1, "Q5": 1, "Q6": 1} and len(reviews["Q2"]) == 2
          and "reviewer edit" not in (REPO / "README").read_text() and unique and len(merged) == 6
          and "NOT_QUALIFIED" in sprint_view and "APPROVED" not in sprint_view and shown["state"]["task"] == "DONE"
          and not left)
    return ok, (f"starts={starts} ordered={ordered} review_after_restart={still} reviews={ {t: len(v) for t, v in reviews.items()} } "
                f"handoffs={len(handoffs)} unique={unique} merged={len(merged)} left={len(left)}")


def quota_fails_over_to_another_cli_and_keeps_the_work():
    (FAKE / "F1").write_text("half")
    dte("provider", "enable", "codex")
    dte("start", "--max-workers", "3")
    add("F1")
    assert until(lambda: agent("w-F1") and (REPO.exists()) and (P.state / "worktrees/F1/half.txt").exists()), dte("status")
    old, before = agent("w-F1")[0], task("F1")
    (FAKE / "quota-F1").touch()
    assert until(lambda: task("F1").get("provider") == "codex" and another("w-F1", [old])), dte("status")
    after = task("F1")
    old_dead = procs.born(old) is None
    kept = sh("git", "show", f"{after['snapshot']}:half.txt")
    status = dte("status")
    go("F1")                                            # delivered by the other CLI; the reviewer is never replaced
    assert until(lambda: task("F1")["review"] == "BLOCKED", 60), dte("status")
    waited = not (FAKE / "F1.reviews").exists()
    dte("provider", "reset", "claude")
    assert until(lambda: done("F1"), 90), dte("status")
    dte("stop")
    ok = (old_dead and kept == "uncommitted work" and after["session"] != before["session"]
          and after["branch"] == before["branch"] and after["digest"] == before["digest"] and after["crashes"] == 0
          and "provider down: claude (QUOTA_EXHAUSTED)" in status and waited)
    return ok, (f"old_process_dead={old_dead} kept={kept!r} provider={after['provider']} "
                f"failovers={after['failovers']} review_waited_for_claude={waited}")


def interrupt_preserves_work_and_resume_finishes():
    (FAKE / "I1").write_text("half")
    dte("start", "--max-workers", "3")
    add("I1")
    assert until(lambda: agent("w-I1") and (P.state / "worktrees/I1/half.txt").exists()), dte("status")
    first = agent("w-I1")[0]
    dte("task", "interrupt", "I1")
    assert until(lambda: "w-I1" not in H.panes() and procs.born(first) is None and task("I1").get("snapshot")), dte("status")
    time.sleep(2)
    stayed = not agent("w-I1") and task("I1")["task"] == "RUNNING"
    dte("task", "resume", "I1")
    assert until(lambda: agent("w-I1")), dte("status")
    go("I1")
    assert until(lambda: done("I1"), 90), dte("status")
    crashes = task("I1")["crashes"]
    dte("stop")
    return stayed and crashes == 0, f"stayed_stopped={stayed} crashes={crashes}"


def operator_switches_provider_by_interruption():
    (FAKE / "O1").write_text("half")
    dte("start", "--max-workers", "3")
    add("O1")
    assert until(lambda: agent("w-O1") and (P.state / "worktrees/O1/half.txt").exists()), dte("status")
    first, before = agent("w-O1")[0], task("O1")
    dte("task", "interrupt", "O1")
    assert until(lambda: procs.born(first) is None and task("O1").get("snapshot")), dte("status")
    dte("provider", "disable", "claude")
    dte("task", "resume", "O1")
    assert until(lambda: task("O1")["provider"] == "codex" and agent("w-O1")), dte("status")
    after = task("O1")
    go("O1")
    assert until(lambda: done("O1"), 90), dte("status")
    dte("provider", "enable", "claude")
    dte("stop")
    ok = (after["branch"] == before["branch"] and after["digest"] == before["digest"] and after["crashes"] == 0
          and "down" not in dte("provider", "list"))
    return ok, f"old_dead=True provider={after['provider']} same_branch={after['branch'] == before['branch']}"


failed = 0
def budget_stops_real_processes_and_resume_finishes():
    (FAKE / "B1").write_text("half")
    dte("start", "--max-workers", "3")
    add("B1")
    assert until(lambda: agent("w-B1") and (P.state / "worktrees/B1/half.txt").exists())
    dte("budget", "set", "task_minutes", "0")
    stopped = until(lambda: "budget exhausted" in task("B1")["attention"] and not agent("w-B1") and "w-B1" not in H.panes())
    saved = sh("git", "show", f"{task('B1')['snapshot']}:half.txt").strip()
    report = dte("diagnose")
    dte("budget", "unset", "task_minutes"); dte("task", "resume", "B1")
    back = until(lambda: agent("w-B1"))
    go("B1")
    finished = until(lambda: done("B1"))
    shown = "task budget exhausted" in report and "dte budget" in report and "herdr" in report
    crashes = task("B1")["crashes"]
    dte("stop")
    return stopped and saved == "uncommitted work" and back and finished and shown and crashes == 0, \
        f"stopped={stopped} snapshot={saved!r} resumed={bool(back)} integrated={finished} diagnose={shown}"


def contract_gates_refuse_a_wrong_delivery_and_approve_the_correction():
    contract = HOME / "c.json"
    contract.write_text(json.dumps({"objective": "C1.txt says ok C1, corrected", "criteria": [
        {"id": "C1", "text": "the corrected content", "check": {"run": "cat C1.txt", "stdout": "ok C1 corrected"}}]}))
    (FAKE / "C1").write_text("half")
    dte("start", "--max-workers", "3")
    dte("task", "add", "C1", "--text", "task C1", "--scope", "C1.txt", "--contract", str(contract), "--accept",
        "test -f C1.txt && printf '<testsuite tests=\"1\"/>' > \"$DTE_REPORT\"")
    go("C1")
    finished = until(lambda: done("C1"), 90)
    t = task("C1")
    states = {n: g["state"] for n, g in t["quality"]["gates"].items()}
    shown = dte("quality", "C1")
    dte("stop")
    ok = (finished and t["refusals"] == 1 and t["quality"]["sha"] == t["candidate"] and "evidence intact" in shown
          and all(v in ("PASS", "NOT_APPLICABLE") for v in states.values()) and states["QA"] == "PASS")
    return ok, f"refusals={t['refusals']} gates={states}"


def a_mission_goes_from_cto_to_workers_to_final_gate():
    repo = HOME / "proj2"                                   # a repository of its own: the mission gets its branch
    repo.mkdir()
    sh("git", "init", "-q", cwd=repo); (repo / "README").write_text("demo\n")
    sh("git", "add", "-A", cwd=repo); sh("git", "commit", "-qm", "base", cwd=repo)
    here = lambda *a: dte(*a, cwd=repo)
    step = lambda tid, deps=(): {"id": tid, "text": f"create M1-{tid}.txt", "scope": [f"M1-{tid}.txt"],
                                 "deps": list(deps), "contract": {"objective": tid, "criteria": [
                                     {"id": "C1", "text": "exists", "check": {"run": f"test -f M1-{tid}.txt"}}]}}
    answers = {"spec": {"objective": "four files", "requirements": ["a"], "acceptance": ["files"], "risks": []},
               "plan": [{"tasks": [step("a"), step("b"), step("c"), step("d", ["a", "b"])]},
                        {"tasks": [{**step("b2"), "continues": "b"}, step("d2", ["a", "b2"])]}, {"tasks": [step("e")]}],
               "decision": [{"decision": "NO_GO", "note": "simulated: a file is missing"},
                            {"decision": "GO", "note": "simulated"}]}
    for name, answer in answers.items():
        (FAKE / f"mission-{name}.json").write_text(json.dumps(answer))
    (HOME / "profile.json").write_text(json.dumps(
        {"name": "lab", "test": 'printf \'<testsuite tests="1"/>\' > "$DTE_REPORT"'}))
    here("init"); here("trust")
    for key, value in (("memory_max_mib", "0"), ("tasks_max", "0")):
        here("policy", "set", key, value)
    for path in (FAKE, ):
        here("policy", "allow-write", str(path))
    here("policy", "allow-read", str(HOME / "bin")); here("policy", "allow-read", str(PKG / "tests"))
    here("profile", "set", str(HOME / "profile.json"))
    here("release", "check", "QA", "test -f README")
    project = Project.open(repo)
    herdr = Herdr(project.session, project.state)
    read = lambda: json.loads((project.state / "mission.json").read_text())
    seen = []
    (FAKE / "M1-b").write_text("blocked")                    # SIMULATED: this one cannot be done as planned
    for tid in ("a", "b2", "c", "d2", "e"):
        (FAKE / f"go-M1-{tid}").touch()
    try:
        here("run", "create the four files")
        ended = until(lambda: seen.append(sorted(herdr.ids())) or read()["phase"] in ("DONE", "BLOCKED"), 150)
        m = read()
        most = max((len([n for n in names if n.startswith("w-")]) for names in seen), default=0)
        roles = {"CTO", "PE", "DEVOPS", "QA", "SECURITY", "RELEASE"}
        time.sleep(3)                                        # the CTO pane is given back after the decision
        seen.append(sorted(herdr.ids()))
        missing = sorted(roles - set(seen[-1]))
        permanent = not missing and all({"DEVOPS", "QA", "SECURITY", "RELEASE"} <= set(n) for n in seen if len(n) >= 6)
        gates = {k: g["state"] for k, g in m.get("gates", {}).items()}
        ok = (ended and m["phase"] == "DONE" and m["decision"]["decision"] == "GO" and most >= 2 and permanent
              and all((repo / f"M1-{t}.txt").exists() for t in ("a", "b2", "c", "d2", "e"))
              and m["replans"] == 1 and "work carried over from" in sh("git", "log", "--format=%s", cwd=repo)
              and len(m["refused"]) == 1)
        native = sorted(set((FAKE / "native").read_text().split())) if (FAKE / "native").exists() else []
        ok = ok and native == ["plan.json", "spec.json"]     # through the CLI's structured output, in the strict sandbox
        for name, answer in (("plan", {"tasks": [{"id": "a", "text": "read the readme"}]}),
                             ("decision", {"decision": "ADOPT", "note": "simulated", "claims": ["a.C1"]})):
            (FAKE / f"mission-{name}.json").write_text(json.dumps(answer))
        (FAKE / "go-M2-a").touch()
        here("research", "what does the readme say?")
        until(lambda: read()["id"] == "M2" and read()["phase"] in ("DONE", "BLOCKED"), 90)
        r, shown = read(), here("progress")
        found = r["phase"] == "DONE" and "[VERIFIED" in shown and "research-M2" in here("context", "list")
        ok = ok and found
        if not ok:
            print(shown)
        return ok, f"research={r['phase']} {r['why']!r} phase={m['phase']} why={m['why']!r} workers_at_once={most} gates={gates} permanent_kept={permanent} missing={missing} structured={native}"
    finally:
        here("stop")


TOKEN = "sk-ant-oat01-" + "FAKE" * 20                       # made up; this container has no network either
LANGUAGES = {
    "python": {"first": {"app.py": "def add(a, b):\n    return a + b\n",
                         "tests/test_app.py": "import sys; sys.path.insert(0, '.')\nimport app\n\ndef test_add():\n    assert app.add(1, 2) == 3\n"},
               "second": {"more.py": "import app\n\ndef double(a):\n    return app.add(a, a)\n",
                          "tests/test_more.py": "import sys; sys.path.insert(0, '.')\nimport more\n\ndef test_double():\n    assert more.double(2) == 4\n"},
               "checks": ["python3 -c 'import app; assert app.add(1, 2) == 3'", "python3 -c 'import more; assert more.double(2) == 4'"]},
    "node": {"first": {"package.json": '{"name": "app", "version": "0.1.0", "private": true}\n', "app.js": "exports.add = (a, b) => a + b;\n",
                       "test/app.js": "const test = require('node:test'), assert = require('node:assert');\n"
                                      "test('add', () => assert.equal(require('../app.js').add(1, 2), 3));\n"},
             "second": {"more.js": "exports.double = a => require('./app.js').add(a, a);\n",
                        "test/more.js": "const test = require('node:test'), assert = require('node:assert');\n"
                                        "test('double', () => assert.equal(require('../more.js').double(2), 4));\n"},
             "checks": ["node -e 'process.exit(require(\"./app.js\").add(1, 2) === 3 ? 0 : 1)'", "node -e 'process.exit(require(\"./more.js\").double(2) === 4 ? 0 : 1)'"]}}


def from_an_empty_folder_to_a_delivery_candidate(language):
    """Only the screen is used, as a person would: set up, choose the team, paste a long mission, answer the CTO, follow, stop.
    SIMULATED: every agent and both providers. REAL: git, Herdr, bubblewrap, the gates and the project's own test runner."""
    dte("stop")
    repo, token, made = HOME / f"new-{language}", HOME / "token", LANGUAGES[language]
    repo.mkdir(); token.write_text(TOKEN); token.chmod(0o600)
    task_ = lambda tid, files, check, deps: {"id": tid, "text": f"build {tid}", "scope": sorted(files), "deps": deps, "contract": {
        "objective": tid, "tdd": {"required": True, "tests": [f for f in files if "test" in f]}, "criteria": [{"id": "C1", "text": "it answers", "check": {"run": check}}]}}
    spec = {"objective": "a small library", "requirements": ["add"], "acceptance": ["it adds"], "risks": [], "stack": language, "stack_why": "the mission asks for it"}
    for name, answer in {"spec": [{**spec, "questions": ["Which numbers?"]}, spec],
                         "plan": {"tasks": [task_("a", made["first"], made["checks"][0], []), task_("b", made["second"], made["checks"][1], ["a"])]},
                         # every item of the mission needs its evidence: a GO without it is refused
                         "decision": {"decision": "GO", "note": "simulated", "requirements": [
                             {"item": n, "met": True, "evidence": "simulated"} for n in range(1, 60)]}}.items():
        (FAKE / f"mission-{name}.json").write_text(json.dumps(answer))
    for tid, files in (("M1-a", made["first"]), ("M1-b", made["second"])):
        (FAKE / f"{tid}.files").write_text(json.dumps(files)); go(tid)
    tmux = lambda *a: sh("tmux", "-L", "e", *a, check=False)
    screen = lambda: tmux("capture-pane", "-p", "-t", "e")
    def press(*keys, then, seconds=30):
        tmux("send-keys", "-t", "e", *keys)
        assert until(lambda: then in screen(), seconds), f"{keys}: no {then!r} in\n{screen()}"
    tmux("new-session", "-d", "-s", "e", "-x", "170", "-y", "45",
         f"cd {repo} && PATH={ENV['PATH']} PYTHONPATH={PKG} DTE_CLAUDE_BIN={ENV['DTE_CLAUDE_BIN']} DTE_CLAUDE_TOKEN_FILE={token} python3 -m dte tui")
    try:
        assert until(lambda: "is not a Git repository" in screen(), 20), screen()
        press("Enter", then="systemd cannot limit")           # what `dte start` would refuse for is said here
        # lab only: this container has no systemd, and the fakes live outside the sandbox
        for rule in (("set", "memory_max_mib", "0"), ("set", "tasks_max", "0"), ("allow-write", str(FAKE)), ("allow-read", str(HOME / "bin")), ("allow-read", str(PKG / "tests"))):
            dte("policy", *rule, cwd=repo)
        press("r", then="Do you trust this folder?"); time.sleep(1); press("Enter", then="please confirm")
        assert str(repo) in screen(), screen()                # which folder, before the answer
        press("y", then="Who should be on your team?"); time.sleep(1)
        asked = screen()                                      # never about money or the language
        assert "Ready: Claude Code, Codex" in asked and "Codex, then Claude Code, sonnet" in asked and not any(w in asked for w in ("US$", "Which language")), asked
        def select(text):
            for _ in range(20):
                if any(l.lstrip("│┃ ").startswith("> " + text) for l in screen().split("\n")) or "> " + text in screen():
                    return
                tmux("send-keys", "-t", "e", "Down"); time.sleep(.3)
            raise AssertionError(f"no {text} in\n{screen()}")
        select("Reviewer"); press("Enter", then="who does it?"); time.sleep(1)      # the reviewer: from Codex to Claude
        select("Claude Code"); press("Enter", then="which model?"); time.sleep(1)
        select("opus"); press("Enter", then="Reviewer            Claude Code, opus"); time.sleep(1)
        tmux("send-keys", "-t", "e", "Up", "Up", "Up"); time.sleep(.5); select("Save as default team")
        press("Enter", then="can read its login"); press("y", then="What are we building today?")
        words = "\n".join(f"{n}. the library adds numbers, requirement {n}" for n in range(400))
        (HOME / "words").write_text(words)
        tmux("load-buffer", str(HOME / "words")); tmux("paste-buffer", "-p", "-t", "e")
        assert until(lambda: f"{len(words)} of 60000" in screen(), 20), screen()
        press("C-s", then="can be read by the agents"); assert "US$" not in screen() and "Codex 5h 10%" in screen(), screen(); time.sleep(1)     # it reads the project once more
        press("Enter", then="needs an answer", seconds=90)
        project = Project.open(repo)
        read = lambda: json.loads((project.state / "mission.json").read_text())
        press("n", then="the CTO asks"); tmux("send-keys", "-t", "e", "-l", "All of them"); press("C-s", then="EXECUTING", seconds=90)
        seen = set()
        ended = until(lambda: seen.update(w for w in ("codex/", "claude/") if w in screen()) or read()["phase"] in ("DONE", "BLOCKED"), 200)
        m, ledger = read(), Store(project.state).load()
        press("1", then="DONE")
        kept = json.loads((project.state.parent / "default-team.json").read_text())
        chosen = (m.get("stack") or {}).get("kind"), json.loads((project.state / "profile.json").read_text())["name"], kept["REVIEWER"]["model"]
        built = all((repo / f).exists() for f in (*made["first"], *made["second"]))
        by = {t["provider"] for t in ledger["tasks"].values()}
        counted = [t["evidence"]["tests"] for t in ledger["tasks"].values()]
        press("x", then="Stop the team")
        for _ in range(12):
            if any("> Stop the team" in l for l in screen().split("\n")):
                break
            tmux("send-keys", "-t", "e", "Down"); time.sleep(.3)
        press("Enter", then="please confirm"); press("y", then="team not running", seconds=90)
        until(lambda: "working: stop the team" not in screen(), 30)
        left = [p.pid for p in procs.snapshot().owned(project.id)]
        leaked = [str(f) for d in (repo, project.state) for f in d.rglob("*") if f.is_file() and not f.is_symlink() and TOKEN.encode() in f.read_bytes()]
        gates = {k: g["state"] for k, g in m.get("gates", {}).items()}
        ok = (ended and m["phase"] == "DONE" and m["text"] == words and m["answers"][0]["answer"] == "All of them" and bool(m.get("foundation")) and built and chosen == (language, language, "opus")
              and by == {"codex"} and min(counted) >= 1 and gates.get("QA") == "PASS" and not left and not leaked)
        return ok, (f"phase={m['phase']} why={m['why']!r} foundation={m.get('foundation')!r} whole_paste={m['text'] == words} developers={by} tests={counted} "
                    f"stack_and_team={chosen} gates={gates} left={left} token_found_in={leaked}" + ("" if ok else dte("progress", cwd=repo) + screen()))
    except Exception:
        print(dte("progress", cwd=repo, check=False)[-3000:])
        raise
    finally:
        tmux("kill-server")
        dte("stop", cwd=repo, check=False)


def python_from_an_empty_folder(): return from_an_empty_folder_to_a_delivery_candidate("python")
def node_from_an_empty_folder(): return from_an_empty_folder_to_a_delivery_candidate("node")


# Each part starts a project of its own in a container of its own, so parts can run at the same time (run.sh does).
PARTS = {
    "1": (middle_row_appears_without_touching_permanent_processes, reconnect_does_not_duplicate, keyboard_mouse_zoom_copy,
          command_center_shows_the_live_team_and_opens_its_terminals, controller_killed_then_restarted,
          deliveries_close_panes_and_release_dependents, worker_killed_work_preserved_and_resumed, permanent_role_killed),
    "2": (herdr_server_killed, stranger_in_worktree_is_never_killed, worker_cannot_tamper,
          lost_conversation_replaced_identity_and_restart_recover_from_records),
    "3": (unknown_dialog, six_workers_is_the_ceiling, stop_and_resume),
    "4": (six_tasks_in_waves_with_review_rejection_and_interruptions,),
    # the first one authorizes the second CLI that the third switches to
    "5": (quota_fails_over_to_another_cli_and_keeps_the_work, interrupt_preserves_work_and_resume_finishes, operator_switches_provider_by_interruption,
          budget_stops_real_processes_and_resume_finishes, contract_gates_refuse_a_wrong_delivery_and_approve_the_correction),
    "6": (a_mission_goes_from_cto_to_workers_to_final_gate,),
    "7": (python_from_an_empty_folder,), "8": (node_from_an_empty_folder,)}
for case in (start_and_layout, *PARTS[sys.argv[1]]):
    began = time.monotonic()
    try:
        ok, info = case()
    except Exception as e:
        ok, info = False, f"{type(e).__name__}: {str(e)[:400]}"
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'} {case.__name__} {time.monotonic() - began:.1f}s {info}", flush=True)
    if not ok:
        try:
            print("  rows:", rows(), "\n ", dte("status").replace("\n", "\n  "))
            tail = [l for l in (P.state / "events.jsonl").read_text().split("\n") if l][-14:]
            print("\n".join("  ev " + l[:220] for l in tail))
        except Exception as e:
            print("  diagnostics failed:", e)
    if not ok and case is start_and_layout:
        print((P.state / "controller.log").read_text()[-2000:])
        break
for f in sorted(FAKE.glob("*.err")):
    print("agent-error", f.stem, f.read_text().replace("\n", " ")[:300])
sys.exit(1 if failed else 0)
