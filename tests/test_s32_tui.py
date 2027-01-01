"""The Command Center as the way in: an empty folder set up from the screen, a long paste, a refusal that keeps the text, and the
sign-in that borrows the terminal. The real `dte` answers in the first test; a recorder stands in for it in the others."""
import json, os, signal, subprocess, sys, threading, time
from pathlib import Path
import pytest
from test_s23_tui import BUILT, screen                                     # noqa: F401 (the fixture)

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not BUILT.exists(), reason="the Command Center is not built")


def test_an_empty_folder_becomes_a_project_from_the_screen(screen, tmp_path):
    here, base = tmp_path / "new-app", tmp_path / "state"
    here.mkdir(); (tmp_path / "bin").mkdir()
    for name in ("claude", "herdr"):                                       # installed here, whatever this machine has
        (tmp_path / "bin" / name).write_text("#!/bin/sh\necho 1.0\n"); (tmp_path / "bin" / name).chmod(0o755)
    git = {f"GIT_{who}_{what}": "t@example.invalid" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
    s = screen("--repo", here, env={"DTE_COMMAND": json.dumps([sys.executable, "-P", "-m", "dte"]), "PYTHONPATH": str(ROOT),
                                    "XDG_STATE_HOME": str(base), "PATH": f"{tmp_path}/bin:{os.environ['PATH']}", **git})
    s.until("is not a Git repository")
    # each step done moves the selection to the next one, and a selected row is drawn again whole
    s.send("\r"); s.until("Trust", 20)                                     # creating it makes the first commit too
    s.send("\r"); s.until("are you sure?"); s.send("y"); s.until("Tests", 20)
    s.send("\r"); s.until("python"); s.send("\r"); s.until("no tests yet", 20)
    log = subprocess.run(["git", "-C", here, "log", "--format=%s"], capture_output=True, text=True, check=True).stdout
    assert len(log.splitlines()) == 1
    s.send("q"); assert s.p.wait(5) == 0


RECORDER = """import json, sys
from pathlib import Path
at, args = Path(sys.argv[1]), sys.argv[2:]
if args[:1] == ["setup"]:
    print((at / "setup.json").read_text()); sys.exit()
with open(at / "asked", "a") as f:
    f.write(json.dumps([args, sys.stdin.read() if args[-1] == "-" else None]) + "\\n")
if args == ["login"]:
    input("TERMINAL-IS-MINE")
if (at / "refuse").exists():
    sys.exit("dte: refused \\x1b[31mfor a reason")
print("mission M1 on mission/M1")
"""


@pytest.fixture
def asked(screen, tmp_path):
    (tmp_path / "recorder.py").write_text(RECORDER)
    setup = {"repo": str(tmp_path), "state": "", "ready": True, "max_text": 60000, "team": {}, "roles": ["CTO"], "providers": [], "presets": [], "projects": [],
             "steps": [{"id": "login", "title": "Claude sign-in", "state": "todo", "detail": "sign in please",
                        "actions": [{"label": "Sign in", "args": ["login"], "terminal": True, "ask": "", "warn": ""}]}]}
    (tmp_path / "setup.json").write_text(json.dumps(setup))
    s = screen("--repo", tmp_path, env={"DTE_COMMAND": json.dumps([sys.executable, str(tmp_path / "recorder.py"), str(tmp_path)])})
    s.until("sign in please")
    return s, lambda: [json.loads(x) for x in (tmp_path / "asked").read_text().splitlines()]


def test_a_long_paste_is_sent_whole_and_a_refusal_keeps_it(asked, tmp_path):
    s, calls = asked
    (tmp_path / "refuse").touch()
    text = "\n".join(f"{n}. requisito com ação e q" for n in range(1500))
    raw = (b"\x1b[200~" + text.replace("\n", "\r").encode() + b"\x1b[201~")
        # more than a terminal's buffer: written while the answer is read
    writer = threading.Thread(target=lambda: [os.write(s.master, raw[i:i + 1000]) for i in range(0, len(raw), 1000)])
    writer.start(); s.until(f"{len(text)} of 60000", 30); writer.join()
    s.send(b"\x13"); seen = s.until("for a reason")
    assert b"\x1b[31mfor" not in seen                                      # a program's escape sequence stays text
    (tmp_path / "refuse").unlink()
    s.send(b"\x1b"); time.sleep(.3)
    s.send("n"); s.until(f"{len(text)} of 60000")
    s.send(b"\x13"); s.until("done: send the mission")
    assert calls() == [[["run", "-"], text]] * 2


def test_a_sign_in_gets_the_whole_terminal_and_gives_it_back(asked):
    s, calls = asked
    s.send("\r"); s.until("TERMINAL-IS-MINE")
    s.send("\n"); s.until("sign in please")
    time.sleep(1.5); s.send("\r"); s.until("TERMINAL-IS-MINE")
    time.sleep(.5)                                                         # python loses an interrupt between its prompt and its read
    os.killpg(s.p.pid, signal.SIGINT)                                      # ctrl+c, as the terminal sends it: to both
    s.until("SIGINT"); assert s.p.poll() is None
    s.send("\r"); time.sleep(.5)
    assert calls() == [[["login"], None]] * 2
    s.send("q"); assert s.p.wait(5) == 0
