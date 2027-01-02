"""Records a person at `dte tui`, in a throwaway HOME, with stand-in programs: cells at 4 frames a second, and what was done when.
Needs pyte, git and bubblewrap. SCENARIO: a empty folder, b code in Java and JavaScript. (The five situations of 3.1.0rc3 are in the history of this file.)
Run it with a /home of its own, so that no real one is seen or touched (SIZE=52x40 for the narrow one):
  bwrap --dev-bind / / --tmpfs /home --dir /home/ana --ro-bind ENGINE /opt --setenv DTE_REPO /opt python first.py SCENARIO OUT.json"""
import fcntl, json, os, pty, re, select, shutil, struct, subprocess, sys, tempfile, termios, time
from pathlib import Path
import pyte
REPO = Path(os.environ["DTE_REPO"]); S = Path(__file__).parent
name, out = sys.argv[1], sys.argv[2]
W, H = map(int, os.environ["SIZE"].split("x")) if "SIZE" in os.environ else (132, 38)
root = Path(tempfile.mkdtemp(prefix=f"rec-{name}.", dir=S)); home = Path("/home/ana"); (root / "bin").mkdir()   # the run has a /home of its own, see rec.sh
for n in ("claude", "herdr", "systemd-run"):
    (root / "bin" / n).write_text("#!/bin/sh\necho 1.0\n"); (root / "bin" / n).chmod(0o755)
said = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "subscriptionType": "pro"}
(root / "bin/claude").write_text(f"#!/bin/sh\ncase \"$1\" in auth) echo '{json.dumps(said)}';; *) echo 1.0;; esac\n")
plan = {"ordinaryUsageAllowed": True, "rateLimits": {"planType": "plus", "credits": {"hasCredits": False, "unlimited": False}, "primary": {"usedPercent": 16, "windowDurationMins": 300, "resetsAt": int(time.time()) + 9000},
        "secondary": {"usedPercent": 12, "windowDurationMins": 10080, "resetsAt": int(time.time()) + 400000}}}
(root / "bin/codex").write_text(f"""#!/usr/bin/python3
import json, sys
if sys.argv[1:2] == ["login"]: print("Logged in using ChatGPT"); sys.exit()
if sys.argv[1:2] != ["app-server"]: print("codex 1.0"); sys.exit()
answers = {{1: {{}}, 2: {{"account": {{"type": "chatgpt", "planType": "plus"}}}}, 3: json.loads({json.dumps(json.dumps(plan))})}}
for line in sys.stdin:
    asked = json.loads(line)
    if "id" in asked: print(json.dumps({{"id": asked["id"], "result": answers[asked["id"]]}}), flush=True)
"""); (root / "bin/codex").chmod(0o755)
(home / ".codex").mkdir(); (home / ".codex/auth.json").write_text("{}")
panes = json.dumps({"result": {"panes": [{"label": r, "pane_id": f"w1:p{n}"} for n, r in enumerate(("CTO", "PE", "DEVOPS", "QA", "SECURITY", "RELEASE"), 1)],
    "layout": {"panes": [{"pane_id": f"w1:p{n}", "rect": {"x": x, "y": y, "width": w, "height": 20}} for n, x, y, w in ((1, 0, 0, 80), (2, 80, 0, 80), (3, 0, 20, 40), (4, 40, 20, 40), (5, 80, 20, 40), (6, 120, 20, 40))]}}})
(root / "bin/herdr").write_text(f"#!/bin/sh\ncase \"$*\" in *\"pane split\"*) sleep 25;; esac  # no terminal can be opened here\necho '{panes}'\n")
env = {"HOME": str(home), "XDG_STATE_HOME": str(root / "state"), "XDG_RUNTIME_DIR": str(root / "run"), "GIT_CONFIG_GLOBAL": "/dev/null", "LANG": "C.UTF-8", "TERM": "xterm-256color",
       "PATH": f"{root}/bin:/usr/bin:/bin", "DTE_CLAUDE_TOKEN_FILE": str(root / "token"), "PYTHONPATH": str(REPO), "COLORTERM": "truecolor"}
def token(): (root / "token").write_text("sk-ant-oat01-" + "FAKE" * 20); (root / "token").chmod(0o600)
def sh(*a, cwd, path=REPO): return subprocess.run(a, cwd=cwd, env={**env, "PYTHONPATH": str(path)}, capture_output=True, text=True, check=True).stdout
dte = lambda *a, cwd, path=REPO: sh(sys.executable, "-P", "-m", "dte", *a, cwd=cwd, path=path)
app = home / {"a": "csv-report", "b": "shop"}[name]; app.mkdir()
notes = []
token()
if name == "b":
    (app / "src/test/java").mkdir(parents=True); (app / "web").mkdir()
    (app / "pom.xml").write_text("<project/>"); (app / "src/test/java/CartTest.java").write_text("class CartTest {}\n")
    (app / "web/package.json").write_text(json.dumps({"scripts": {"test": "vitest run"}, "devDependencies": {"vitest": "4"}})); (app / "web/cart.test.js").write_text("test('x', () => {})\n")
pid, fd = pty.fork()
if pid == 0:
    os.chdir(app); os.execve(sys.executable, [sys.executable, "-P", "-m", "dte", "tui"], env)
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", H, W, 0, 0))
scr = pyte.Screen(W, H); st = pyte.ByteStream(scr); frames = []; t0 = time.time(); last = 0.0
hide = str(root)
def snap():
    rows = []
    for y in range(H):
        runs = []
        for x in range(W):
            c = scr.buffer[y][x]; fg, bg = (c.bg, c.fg) if c.reverse else (c.fg, c.bg); k = [fg, bg, int(c.bold)]
            if runs and runs[-1][:3] == k: runs[-1][3] += c.data
            else: runs.append([*k, c.data])
        rows.append(runs)
    return rows
def run(seconds):
    global last
    end = time.time() + seconds
    while time.time() < end:
        if select.select([fd], [], [], .02)[0]:
            try: st.feed(os.read(fd, 65536))
            except OSError: return
        t = time.time() - t0
        if t - last >= .25: last = t; frames.append([round(t, 2), snap()])
def see(*texts, limit=20):
    end = time.time() + limit
    while not all(any(t in l for l in scr.display) for t in texts):
        if time.time() > end: print("\n".join(scr.display)); raise SystemExit(f"{name}: never saw {texts}")
        run(.1)
    notes.append(f"{time.time() - t0:5.1f}s saw {' + '.join(texts)}"); run(1.6)
def do(keys, what): notes.append(f"{time.time() - t0:5.1f}s {what}"); os.write(fd, keys.encode()); run(.3)
def say(text):
    notes.append(f"{time.time() - t0:5.1f}s types: {text}")
    for c in text: os.write(fd, c.encode()); run(.035)
def click(text):
    y, l = next((y, l) for y, l in enumerate(scr.display) if text in l); do(f"\x1b[<0;{l.index(text) + 2};{y + 1}M\x1b[<0;{l.index(text) + 2};{y + 1}m", f"clicks {text!r}")
up, down, right = "\x1b[A", "\x1b[B", "\x1b[C"; words = "A command that turns a CSV of sales into a summary by month. A bad line is named with its number."
def to(text):
    for _ in range(25):
        if any(f"> {text}" in l for l in scr.display): return
        do(down, "down"); run(.1)
    raise SystemExit(f"{name}: never reached {text}")
see("Let's create your project here"); do("\r", "enter")
if name == "b": see("starting point"); do("\r", "enter"); see("please confirm"); do("y", "y")
see("Do you trust this folder?"); do("\r", "enter"); see("please confirm"); do("y", "y")
if name == "b": run(4)
if name == "a":
    see("Who should be on your team?"); run(2); to("Reviewer"); do("\r", "enter: the Reviewer"); see("Substitute, when"); run(1.2); do("\r", "enter: Claude Code"); run(1); to("opus"); run(.8); do("\r", "enter: opus"); run(1.5)
    do(up, "up")
    for _ in range(12):
        if any("> Save as default team" in l for l in scr.display): break
        do(up, "up")
    run(.8); do("\r", "enter: save as default team"); see("please confirm"); run(1.5); do("y", "y")
    see("What are we building today?"); say(words); run(1); do("\x13", "ctrl+s"); see("ready to start?"); run(2.5); do("\r", "enter: start"); see("M1"); run(5)
ms = [json.loads(f.read_text()) for f in (root / "state/dte").glob("*/mission.json")]
notes.append("mission recorded: " + (f"{ms[0]['id']} {ms[0]['phase']} {ms[0]['text']!r}" if ms else "none"))
os.kill(pid, 15); os.waitpid(pid, 0)
subprocess.run([sys.executable, "-P", "-m", "dte", "stop"], cwd=app, env=env, capture_output=True, timeout=60)
text = json.dumps({"cols": W, "lines": H, "frames": frames}, ensure_ascii=False)
assert "FAKEFAKE" not in text
Path(out).write_text(text); Path(out).with_suffix(".txt").write_text("\n".join(notes).replace(hide, "/home") + "\n"); print(name, len(frames), "frames;", notes[-1])
shutil.rmtree(root, ignore_errors=True)
