"""The Command Center in a real pseudo-terminal: keys, mouse, resizing, the trip to Herdr and back, and leaving the
terminal as it was. Herdr is a stand-in script here."""
import fcntl, json, os, pty, re, select, signal, struct, subprocess, termios, time
from pathlib import Path
import pytest
from dte import procs

BUILT = Path(__file__).resolve().parents[1] / "rust/target/release/dte-tui"
pytestmark = pytest.mark.skipif(not BUILT.exists(), reason="the Command Center is not built")


class Screen:
    def __init__(self, *args, size=(40, 130), env=None):
        self.master, slave = pty.openpty()
        self.resize(*size)
        self.before = termios.tcgetattr(slave)
        self.slave, self.seen = slave, b""
        self.p = subprocess.Popen([BUILT, *map(str, args)], stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                                  env={**os.environ, "TERM": "xterm-256color", "LANG": "C.UTF-8", "LC_ALL": "", **(env or {})})

    def resize(self, rows, cols):
        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        if hasattr(self, "p"):
            self.p.send_signal(signal.SIGWINCH)

    def until(self, text, limit=10):
        """Reads until `text` arrives; returns what came since the last call."""
        start, end = len(self.seen), time.monotonic() + limit
        # a screen is drawn by its differences: a space that was already there is a move of the cursor
        bare = lambda b: re.sub(rb"\x1b\[[0-9;?]*[A-Za-z]|\s", b"", b)
        while text.encode() not in self.seen[start:] and (b"\x1b" in text.encode() or bare(text.encode()) not in bare(self.seen[start:])):
            assert time.monotonic() < end, f"no {text!r} in {self.seen[start:][-3000:]!r}"
            if select.select([self.master], [], [], 0.1)[0]:
                self.seen += os.read(self.master, 65536)
        return self.seen[start:]

    def send(self, keys):
        os.write(self.master, keys if isinstance(keys, bytes) else keys.encode())

    def close(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        os.close(self.slave); os.close(self.master)


@pytest.fixture
def screen():
    made = []
    def make(*a, **k):
        made.append(Screen(*a, **k))
        return made[-1]
    yield make
    for s in made:
        s.close()


def test_keys_mouse_resize_and_a_clean_exit(screen):
    s = screen("--demo")
    s.until("DEMO")
    s.send("4"); s.until("list price")
    s.send("?"); s.until("everywhere")
    s.send(b"\x1b"); time.sleep(.3)
    assert s.p.poll() is None                                   # escape closed the help, not the program
    s.send(b"\x1b[<0;50;2M"); s.until("research and memory")    # a click on the fifth tab
    s.resize(24, 70); s.send("1"); s.until("PE")
    s.resize(3, 10); time.sleep(.3); s.resize(41, 130)
    s.until("\x1b[41;")                                         # drawn at the new size: crossterm 0.29 holds back a key that comes
    s.send("q")                                                 # with a resize until the next key (docs/guide/limitations.md)
    assert s.p.wait(5) == 0
    s.until("\x1b[?1049l")                                      # out of the alternate screen
    assert b"\x1b[?1000l" in s.seen and termios.tcgetattr(s.slave) == s.before


def test_the_real_terminals_open_in_herdr_and_the_screen_comes_back(screen, tmp_path):
    state = tmp_path / "proj-1"; state.mkdir()
    (state / "controller.json").write_text(json.dumps({"pid": os.getpid(), "start": procs.born(os.getpid())}))
    (state / "state.json").write_text('{"tasks": {}}')
    fake = tmp_path / "bin/herdr"; fake.parent.mkdir()
    fake.write_text(f"""#!/bin/sh
echo "$@" >> {tmp_path}/asked
case "$1" in pane) echo '{{"result":{{"panes":[{{"label":"CTO","pane_id":"w1:p1"}},{{"label":"PE","pane_id":"w1:p2"}}]}}}}';;
  --session) echo HERDR-HERE; read line;; esac
""")
    fake.chmod(0o755)
    s = screen("--state", state, env={"PATH": f"{fake.parent}:{os.environ['PATH']}"})
    s.until("team ready")
    s.send("j"); s.send("a"); s.until("HERDR-HERE")
    s.send("\n"); s.until("team ready")
    s.send("j"); s.send("a"); s.until("DEVOPS has no terminal open now")          # never someone else's instead
    s.send("q"); assert s.p.wait(5) == 0
    assert (tmp_path / "asked").read_text().splitlines() == [
        "pane list --session dte-proj-1", "pane zoom w1:p2 --on --session dte-proj-1", "--session dte-proj-1",
        "pane zoom w1:p2 --off --session dte-proj-1", "pane list --session dte-proj-1"]


def test_a_stopped_project_and_a_demo_open_no_terminal(screen, tmp_path):
    s = screen("--state", tmp_path); s.until("team not running"); s.send("a"); s.until("its terminals open when it starts")
    s = screen("--demo"); s.until("DEMO"); s.send("a"); s.until("simulation")


def test_nothing_is_written_to_the_project(tmp_path):
    (tmp_path / "state.json").write_text('{"tasks": {}}')
    os.chmod(tmp_path, 0o500)
    try:
        before = sorted((p.name, p.stat().st_mtime_ns) for p in tmp_path.iterdir())
        for tab in ("overview", "agents", "tasks", "usage", "research", "metrics", "logs", "team", "setup"):
            subprocess.run([BUILT, "--state", tmp_path, "--once", "--tab", tab], check=True, capture_output=True)
        assert sorted((p.name, p.stat().st_mtime_ns) for p in tmp_path.iterdir()) == before
    finally:
        os.chmod(tmp_path, 0o700)


def test_a_reader_that_leaves_early_is_not_a_crash():
    read, write = os.pipe(); os.close(read)
    p = subprocess.run([BUILT, "--demo", "--once"], stdout=write, stderr=subprocess.PIPE, text=True); os.close(write)
    assert p.returncode == 0 and not p.stderr


def test_without_a_terminal_or_with_wrong_options_it_says_so():
    run = lambda *a: subprocess.run([BUILT, *a], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert "needs a terminal" in run("--demo").stderr
    assert run("--state", "/nonexistent").returncode == 2 and run("--demo", "--size", "0x0").returncode == 2
