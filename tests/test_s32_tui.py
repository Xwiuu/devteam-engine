"""The Command Center as the way in: a long paste, a refusal that keeps the text, and the
sign-in that borrows the terminal. A recorder stands in for `dte`; the real one answers in test_s37_guide.py."""
import json, os, signal, sys, threading, time
from pathlib import Path
import pytest
from test_s23_tui import BUILT, screen                                     # noqa: F401 (the fixture)

pytestmark = pytest.mark.skipif(not BUILT.exists(), reason="the Command Center is not built")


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
             "origin": "project", "cap": 1, "mission": {"id": "M0"},
             "steps": [{"id": "login", "title": "Claude sign-in", "state": "todo", "detail": "sign in please", "asks": "Connect", "why": "",
                        "actions": [{"label": "Sign in", "args": ["login"], "terminal": True, "ask": "", "warn": ""}]}]}
    (tmp_path / "setup.json").write_text(json.dumps(setup))
    s = screen("--repo", tmp_path, env={"DTE_COMMAND": json.dumps([sys.executable, str(tmp_path / "recorder.py"), str(tmp_path)])})
    s.until("sign in please")
    return s, lambda: [json.loads(x) for x in (tmp_path / "asked").read_text().splitlines()]


def test_a_long_paste_is_sent_whole_and_a_refusal_keeps_it(asked, tmp_path):
    s, calls = asked
    done = (tmp_path / "setup.json").read_text().replace('"todo"', '"done"')
    (tmp_path / "setup.json").write_text(done)                            # signed in elsewhere: looking again is enough
    s.send("r"); s.until("everything is ready")
    (tmp_path / "refuse").touch()
    text = "\n".join(f"{n}. requisito com ação e q" for n in range(1500))
    raw = (b"\x1b[200~" + text.replace("\n", "\r").encode() + b"\x1b[201~")
        # more than a terminal's buffer: written while the answer is read
    writer = threading.Thread(target=lambda: [os.write(s.master, raw[i:i + 1000]) for i in range(0, len(raw), 1000)])
    writer.start(); s.until(f"{len(text)} of 60000", 30); writer.join()
    s.send(b"\x13"); s.until("ready to start?"); time.sleep(1); s.send("\r"); seen = s.until("for a reason")
    assert b"\x1b[31mfor" not in seen                                      # a program's escape sequence stays text
    (tmp_path / "refuse").unlink()
    s.send(b"\x1b"); time.sleep(.3)
    time.sleep(1); s.send(b"\x13"); s.until("ready to start?"); time.sleep(1); s.send("\r"); s.until("done: send the mission")
    assert calls() == [[["run", "-"], text]] * 2


def test_a_sign_in_gets_the_whole_terminal_and_gives_it_back(asked):
    s, calls = asked
    s.send("\r"); s.until("TERMINAL-IS-MINE")
    s.send("\n"); s.until("sign in please")
    time.sleep(1.5); s.send("\r"); s.until("TERMINAL-IS-MINE")
    time.sleep(.5)                                                         # python loses an interrupt between its prompt and its read
    os.killpg(s.p.pid, signal.SIGINT)                                      # ctrl+c, as the terminal sends it: to both
    s.until("SIGINT"); assert s.p.poll() is None; time.sleep(.8)                   # an enter right after the last one would be the same gesture
    s.send("\r"); time.sleep(.5)
    assert calls() == [[["login"], None]] * 2
    s.send("q"); assert s.p.wait(5) == 0
