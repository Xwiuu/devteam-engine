"""Records a person at `dte tui`, in a throwaway HOME, with stand-in programs: cells at 4 frames a second, and what was done when.
Needs pyte, git and bubblewrap. SCENARIO: a empty folder, b code without setup, c project of 3.0, d interrupted mission, e no provider.
Run it with a /home of its own, so that no real one is seen or touched (DTE_OLD: dte-3.0.0rc10.tar.gz, for c; SIZE=52x40 for the narrow one):
  bwrap --dev-bind / / --tmpfs /home --dir /home/ana --ro-bind ENGINE /opt --setenv DTE_REPO /opt python first.py SCENARIO OUT.json"""
import fcntl, json, os, pty, re, select, shutil, struct, subprocess, sys, tempfile, termios, time
from pathlib import Path
import pyte
REPO = Path(os.environ["DTE_REPO"]); S = Path(__file__).parent
name, out = sys.argv[1], sys.argv[2]
W, H = map(int, os.environ["SIZE"].split("x")) if "SIZE" in os.environ else (80, 24) if name == "b" else (132, 38)
root = Path(tempfile.mkdtemp(prefix=f"rec-{name}.", dir=S)); home = Path("/home/ana"); (root / "bin").mkdir()   # the run has a /home of its own, see rec.sh
for n in ("claude", "herdr", "systemd-run"):
    (root / "bin" / n).write_text("#!/bin/sh\necho 1.0\n"); (root / "bin" / n).chmod(0o755)
panes = json.dumps({"result": {"panes": [{"label": r, "pane_id": f"w1:p{n}"} for n, r in enumerate(("CTO", "PE", "DEVOPS", "QA", "SECURITY", "RELEASE"), 1)],
    "layout": {"panes": [{"pane_id": f"w1:p{n}", "rect": {"x": x, "y": y, "width": w, "height": 20}} for n, x, y, w in ((1, 0, 0, 80), (2, 80, 0, 80), (3, 0, 20, 40), (4, 40, 20, 40), (5, 80, 20, 40), (6, 120, 20, 40))]}}})
(root / "bin/herdr").write_text(f"#!/bin/sh\ncase \"$*\" in *\"pane split\"*) sleep 25;; esac  # no terminal can be opened here\necho '{panes}'\n")
env = {"HOME": str(home), "XDG_STATE_HOME": str(root / "state"), "XDG_RUNTIME_DIR": str(root / "run"), "GIT_CONFIG_GLOBAL": "/dev/null", "LANG": "C.UTF-8", "TERM": "xterm-256color",
       "PATH": f"{root}/bin:/usr/bin:/bin", "DTE_CLAUDE_TOKEN_FILE": str(root / "token"), "PYTHONPATH": str(REPO), "COLORTERM": "truecolor"}
def token(): (root / "token").write_text("sk-ant-oat01-" + "FAKE" * 20); (root / "token").chmod(0o600)
def sh(*a, cwd, path=REPO): return subprocess.run(a, cwd=cwd, env={**env, "PYTHONPATH": str(path)}, capture_output=True, text=True, check=True).stdout
dte = lambda *a, cwd, path=REPO: sh(sys.executable, "-P", "-m", "dte", *a, cwd=cwd, path=path)
app = home / {"a": "csv-report", "b": "shop", "c": "old-project", "d": "site", "e": "api"}[name]; app.mkdir()
notes = []
if name != "e": token()
if name == "b": (app / "package.json").write_text("{}"); (app / "index.js").write_text("console.log(1);\n")
if name in "cde":
    sh("git", "init", "-q", "-b", "main", cwd=app); (app / "main.py").write_text("print(1)\n"); sh("git", "add", "-A", cwd=app)
    sh("git", "-c", "user.name=a", "-c", "user.email=a@example.invalid", "commit", "-q", "-m", "code", cwd=app)
    path = REPO
    if name == "c":                                    # the real 3.0.0rc10 makes the project
        subprocess.run(["tar", "xzf", os.environ["DTE_OLD"], "-C", str(root)], check=True); path = root / "dte-3.0.0rc10"
    notes.append("prepared by " + dte("--version", cwd=app, path=path).strip())
    dte("init", cwd=app, path=path); dte("trust", cwd=app, path=path); dte("profile", "set", "python", cwd=app, path=path)
    state = next((root / "state/dte").glob("*/project.json")).parent
    if name == "d":
        (state / "mission.json").write_text(json.dumps({"id": "M4", "kind": "build", "phase": "EXECUTING", "text": "A page with our opening hours, in two languages.", "history": [], "questions": [], "answers": [], "tasks": []}))
    if name == "e":
        dte("team", "preset", "economy", cwd=app); dte("team", "set", "QA", "codex", cwd=app); dte("policy", "set", "api_max_usd", "1", cwd=app)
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
if name == "a":
    see("Let's create your project here"); do("\r", "enter"); see("Do you trust this folder?"); do("\r", "enter"); see("please confirm"); do("y", "y")
    see("Which language"); do("\r", "enter: python"); see("How should your team work?"); do(up, "up"); run(1.2); do(down, "down"); run(.8); do(down, "down"); run(1.2); do(up, "up"); run(.8); do("\r", "enter: balanced")
    see("How much may this project spend?"); do("\r", "enter: US$ 5"); see("What are we building today?"); say(words); run(1); do("\x13", "ctrl+s"); see("ready to start?"); run(2); do("\r", "enter: start"); see("M1"); run(5)
if name == "b":
    see("Let's create"); click("Create the project here"); see("starting point"); click("Commit these"); see("please confirm"); click("yes, do it"); see("Do you trust"); click("Trust this repository"); see("please confirm"); click("yes, do it")
    see("looks like node"); click("Use node"); see("How should your team work?"); click("Economy"); see("How much"); click("US$ 1"); see("What are we building today?"); say("Show the cart total with tax."); run(1); click("[ Start mission ]"); see("ready to start?"); click("[ Start mission ]"); see("M1"); run(3)
if name == "c":
    see("earlier version"); run(2); do("\r", "enter: keep everything"); see("What are we building today?"); do("\x10", "ctrl+p"); see("type to search"); say("preset"); run(1); do("\x1b", "esc"); run(1); say("Add a --json option."); do("\x13", "ctrl+s"); see("ready to start?", "No spending limit"); run(2); do("\r", "enter: start"); see("M1"); run(3)
if name == "d":
    see("was interrupted", "Resume mission"); run(2); do("\r", "enter: resume"); see("start the team"); run(5)
if name == "e":
    see("Connect your Claude account"); run(1); do("\x1b", "esc: later"); see("Finish the setup"); do("\x1b", "esc"); say("") ; do("\x1b", "esc: back to the text"); say("An endpoint that lists orders."); do("\x13", "ctrl+s"); see("Connect your Claude account", "your text is kept"); run(1)
    token(); notes.append("(signed in outside the screen: the browser step is simulated)"); do("r", "r: check again"); see("What are we building today?", "lists orders"); do("\x13", "ctrl+s"); see("Codex is not ready"); run(2)
    click("[ Configure team ]"); see("QA", "codex"); do("p", "p: presets"); see("Economy"); run(1); click("Economy"); see("please confirm"); do("y", "y"); see("team preset: economy"); do("1", "1: overview"); see("lists orders"); do("\x13", "ctrl+s"); see("ready to start?"); run(2); do("\r", "enter: start"); see("M1"); run(3)
ms = [json.loads(f.read_text()) for f in (root / "state/dte").glob("*/mission.json")]
notes.append("mission recorded: " + (f"{ms[0]['id']} {ms[0]['phase']} {ms[0]['text']!r}" if ms else "none"))
os.kill(pid, 15); os.waitpid(pid, 0)
subprocess.run([sys.executable, "-P", "-m", "dte", "stop"], cwd=app, env=env, capture_output=True, timeout=60)
text = json.dumps({"cols": W, "lines": H, "frames": frames}, ensure_ascii=False)
assert "FAKEFAKE" not in text
Path(out).write_text(text); Path(out).with_suffix(".txt").write_text("\n".join(notes).replace(hide, "/home") + "\n"); print(name, len(frames), "frames;", notes[-1])
shutil.rmtree(root, ignore_errors=True)
