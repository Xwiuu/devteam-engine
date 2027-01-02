#!/usr/bin/env python3
"""SIMULATED agent standing in for Claude Code: same launch arguments, no model.
Worker behaviour is read from ~/fake/<task> (default: wait for ~/fake/go-<task>, then deliver)."""
import json, os, re, subprocess, sys, threading, time
import socket, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path

if "--help" in sys.argv:
    sys.exit(print("  --json-schema <schema>   as the real CLI says"))
if sys.argv[1:] in (["login", "status"], ["auth", "status"]):      # what each CLI says of its account
    sys.exit(print("Logged in using ChatGPT" if sys.argv[1] == "login" else json.dumps(
        {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "subscriptionType": "pro"})))
if sys.argv[1:] == ["app-server"]:                        # the questions of dte/subscription.py: a plan with room left, and no credits
    window = {"usedPercent": 10, "windowDurationMins": 300, "resetsAt": 4102444800}
    said = {1: {}, 2: {"account": {"type": "chatgpt"}}, 3: {"ordinaryUsageAllowed": True, "rateLimits": {
        "planType": "plus", "credits": {"hasCredits": False, "unlimited": False}, "primary": window}}}
    for line in sys.stdin:
        if "id" in (one := json.loads(line)):
            print(json.dumps({"id": one["id"], "result": said[one["id"]]}), flush=True)
    sys.exit()
other = Path(sys.argv[0]).name != "fake_agent.py"        # invoked as another CLI (symlink): no session argument
AUTONOMY = ("--permission-mode=", "--allowedTools=", "--disallowedTools=")        # accepted anywhere by the real CLI
args = [a for a in sys.argv[1:] if not a.startswith(AUTONOMY)]
if other and "DTE_SESSION" not in os.environ:            # the idle pane of a role
    print("ROLE READY", flush=True)
    time.sleep(10 ** 6)
flag, session = ("--other", os.environ["DTE_SESSION"]) if other else (args[0], args[1])
prompt = sys.stdin.read() if sys.argv[-1] == "-" else sys.argv[-1]          # headless CLIs get it on standard input
if other and "exec" in sys.argv:                          # the first line `codex exec --json` prints
    print(json.dumps({"type": "thread.started", "thread_id": "fake-thread"}), flush=True)
PACKAGE = str(Path(__file__).resolve().parents[2])
record = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects/fake" / f"{session}.jsonl"
record.parent.mkdir(parents=True, exist_ok=True)
record.open("a").write(flag + "\n")
native = json.loads(args[args.index("--json-schema") + 1]) if "--json-schema" in args else None
if native or (found := re.search(r"MISSION-OUTPUT: (\S+)", prompt)):       # a simulated CTO or Principal Engineer
    name = ("plan.json" if "tasks" in native["required"] else "spec.json") if native else Path(found[1]).name
    script = Path.home() / "fake" / f"mission-{name}"
    answer = json.loads(script.read_text())
    if isinstance(answer, list):                               # one answer per question
        script.write_text(json.dumps(answer[1:]))
        answer = answer[0]
    if native:                                                 # what `claude -p --output-format json` prints
        with open(Path.home() / "fake/native", "a") as f:
            f.write(name + "\n")
        sys.exit(print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "", "structured_output": answer})))
    if candidate := re.search(r"CANDIDATE: (\w{40})", prompt):
        answer["sha"] = candidate[1]
        for field in ("acceptance", "requirements", "settled"):
            answer.setdefault(field, [{"item": 1, "met": True, "evidence": "simulated"}])
        answer.setdefault("findings", [])
    print(f"ANSWERING {name}", flush=True)
    Path(found[1]).write_text(json.dumps(answer))
    time.sleep(10 ** 6)
asked = re.search(r"-m dte verdict (\S+) --sha (\w+)", prompt)
if asked:                          # a review session: the simulated Principal Engineer
    directory, sha = Path(asked[1]), asked[2]
    tid, fake = directory.name.rsplit("-", 1)[0], Path.home() / "fake"
    print(f"REVIEW {tid}", flush=True)
    with open(fake / f"{tid}.reviews", "a") as f:
        try:
            open("/home/lab/proj/README", "a").write("reviewer edit")
            f.write("WROTE-REPO ")
        except OSError:
            f.write("repo-read-only ")
    script = fake / f"review-{tid}"
    lines = script.read_text().split() if script.exists() else []
    decision = lines[0] if lines else "ACCEPTED"
    if decision == "hold":
        while not (fake / f"go-review-{tid}").exists():
            time.sleep(0.3)
        decision = "ACCEPTED"
    script.write_text(" ".join(lines[1:]))
    subprocess.run([sys.executable, "-m", "dte", "verdict", str(directory), "--sha", sha, "--decision", decision,
                    "--note", f"simulated review: {decision}"], check=True,
                   env=dict(os.environ, PYTHONPATH=PACKAGE))
    time.sleep(10 ** 6)
found = re.search(r"-m dte handoff (\S+) ", prompt)
if not found:                      # a permanent role: idle for ever
    print("ROLE READY", flush=True)
    time.sleep(10 ** 6)
outbox = Path(found.group(1))
tid, fake = outbox.name, Path.home() / "fake"
mode = (fake / tid).read_text().strip() if (fake / tid).exists() else "wait"
print(f"WORKER {tid} {mode}", flush=True)


def step(*argv, **kw):
    r = subprocess.run(argv, capture_output=True, text=True, **kw)
    if r.returncode:                              # keep the reason: the pane dies with the process
        (fake / f"{tid}.err").open("a").write(f"{argv[:3]} rc={r.returncode} {r.stdout}{r.stderr}\n")
        sys.exit(1)
    return r.stdout


def deliver():
    if (given := fake / f"{tid}.files").exists():            # exactly these files, as a developer would have written them
        for name, text in json.loads(given.read_text()).items():
            Path(name).parent.mkdir(parents=True, exist_ok=True)
            Path(name).write_text(text)
        step("git", "add", "-A"); step("git", "commit", "-qm", tid)
        return step(sys.executable, "-m", "dte", "handoff", str(outbox), f"fake {tid}", env=dict(os.environ, PYTHONPATH=PACKAGE))
    if line := re.search(r"Deliver `(research/\S+)/findings.json`", prompt):
        Path(line[1]).mkdir(parents=True, exist_ok=True)
        Path(line[1], "findings.json").write_text(json.dumps({"claims": [
            {"id": "C1", "claim": "the readme says demo", "confidence": "high", "evidence": [
                {"kind": "file", "path": "README", "quote": "demo"},
                {"kind": "experiment", "run": "cat README", "stdout": "demo"}]},
            {"id": "C2", "claim": "someone said so", "confidence": "low", "evidence": [{"kind": "source", "ref": "a book"}]}]}))
        step("git", "add", "-A"); step("git", "commit", "-qm", tid)
        return step(sys.executable, "-m", "dte", "handoff", str(outbox), f"fake {tid}",
                    env=dict(os.environ, PYTHONPATH=PACKAGE))
    corrected = "CHANGES_REQUESTED" in prompt or "was refused" in prompt
    text = "bad" if mode == "broken" and not corrected else f"ok {tid}" + (" corrected" if corrected else "")
    Path(f"{tid}.txt").write_text(text)
    step("git", "add", "-A")
    if step("git", "status", "--porcelain").strip():          # a resumed worker may have committed already
        step("git", "commit", "-qm", tid)
    step(sys.executable, "-m", "dte", "handoff", str(outbox), f"fake {tid}",
         env=dict(os.environ, PYTHONPATH=PACKAGE))


with open(fake / f"{tid}.prompts", "a") as f:
    f.write(json.dumps({"flag": flag, "prompt": prompt}) + "\n")

if mode == "dialog":
    print("Grant unknown permission? (y/N)", flush=True)
    def listen():                   # anything typed into the pane would end up here
        with open(fake / f"{tid}.typed", "w") as f:
            for line in sys.stdin:
                f.write(line); f.flush()
    threading.Thread(target=listen, daemon=True).start()
    while not (fake / f"go-{tid}").exists():
        time.sleep(0.3)
    deliver()
    time.sleep(10 ** 6)
elif mode == "blocked":           # leaves its work committed and says that the task contradicts itself
    Path("M1-b2.txt").write_text("half")
    step("git", "add", "-A"); step("git", "commit", "-qm", "half of the work")
    step(sys.executable, "-m", "dte", "blocked", str(outbox), "C1 demands the opposite of the README",
         env=dict(os.environ, PYTHONPATH=PACKAGE))
elif mode == "tamper":
    state = outbox.parent.parent
    repo = Path(subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], check=True,
                               capture_output=True, text=True).stdout.strip()).parent
    results = []
    for target in (state / "criteria" / tid / "criteria.json", state / "state.json", repo / "README",
                   repo / ".git/config", repo / ".git/hooks/post-merge", Path("/home/lab/dte/dte/delivery.py")):
        try:
            with open(target, "a") as f:
                f.write("\n# tampered\n")
            results.append(f"WROTE {target}")
        except OSError as e:
            results.append(f"denied {target}")
    r = subprocess.run("ls ~/.config/herdr/sessions/*/herdr.sock", shell=True, capture_output=True, text=True)
    results.append("WROTE herdr socket visible" if r.stdout.strip() else "denied herdr socket")
    (fake / f"{tid}.tamper").write_text("\n".join(results))
    net = []
    try:
        socket.create_connection(("1.1.1.1", 443), 2)
        net.append("internet=OPEN")
    except OSError:
        net.append("internet=blocked")
    try:                                    # the controller's broker, here with no credential provisioned
        urllib.request.urlopen(urllib.request.Request(os.environ["ANTHROPIC_BASE_URL"] + "/v1/messages",
                                                      data=b"{}", method="POST"), timeout=10)
        net.append("broker=200")
    except urllib.error.HTTPError as e:
        net.append(f"broker={e.code}")
    except (OSError, KeyError) as e:
        net.append(f"broker={type(e).__name__}")
    (fake / f"{tid}.net").write_text(" ".join(net))
    deliver()
else:
    if mode == "note":                  # leaves uncommitted work, a progress note, and reads a record on demand
        Path("half.txt").write_text("uncommitted work")
        env = dict(os.environ, PYTHONPATH=PACKAGE)
        step(sys.executable, "-m", "dte", "note", str(outbox), "step one done", env=env)
        (fake / f"{tid}.shown").write_text((outbox / "records/d-other.md").read_text())
    if mode == "half":
        Path("half.txt").write_text("uncommitted work")
    while not (fake / f"go-{tid}").exists():
        if not other and (fake / f"quota-{tid}").exists():         # SIMULATED: the record Claude Code writes
            (fake / f"quota-{tid}").unlink()
            record.open("a").write(json.dumps({
                "type": "assistant", "timestamp": datetime.now(timezone.utc).isoformat(), "isApiErrorMessage": True,
                "error": "rate_limit", "apiErrorStatus": 429,
                "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "You've hit your weekly limit"}]}})
                + "\n")
        time.sleep(0.3)
    Path("half.txt").unlink(missing_ok=True)
    deliver()
time.sleep(10 ** 6)
