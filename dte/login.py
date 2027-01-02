"""`dte login`: runs the official `claude setup-token` and puts the token where only the controller's broker reads it.
Its screen is never shown, because it prints the token: only the sign-in address and the outcome are."""
import fcntl, os, pty, re, select, signal, struct, sys, termios, time
from pathlib import Path

from . import broker

TOKEN = re.compile(rb"sk-ant-oat\d\d-[A-Za-z0-9_-]{40,}")
ADDRESS = re.compile(rb"https://[^\s\x07\x1b]+")
ESCAPES = re.compile(rb"\x1b(?:\[[0-9;?<>=]*[A-Za-z]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[=>()][A-Z0-9]?)")


class Failed(ValueError): pass


def _destination():
    given = os.environ.get("DTE_CLAUDE_TOKEN_FILE")
    path = Path(given) if given else broker.stored()
    if given and any((d / ".git").exists() for d in path.absolute().parents):
        raise Failed(f"{path} is inside a Git repository")       # said before a token exists, not after
    return path


def _store(path, token):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path == broker.stored():                                 # HOME itself may be a repository: nothing here ever enters it
        (path.parent / ".gitignore").write_text("*\n")
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(token)
    os.replace(tmp, path)


def login(force=False, timeout=600, say=print, typed=None):
    """Store a token made for DTE; returns its path. `typed`: where a code pasted by the person is read from."""
    path = _destination()
    if broker.read_credential(broker.credential())[0] and not force:
        raise Failed("a token is already stored (each login creates another one-year token): use --force to replace it")
    command = os.environ.get("DTE_CLAUDE_BIN", "claude")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvpe(command, [command, "setup-token"], {**env, "TERM": "xterm-256color"})
        finally:
            os._exit(127)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 1000, 0, 0))        # a wrapped token would be cut
    typed = sys.stdin if typed is None and sys.stdin and sys.stdin.isatty() else typed
    seen, shown, ended, end = b"", False, False, time.monotonic() + timeout
    say("Sign in in the browser window that opens.")
    try:
        while not ended and time.monotonic() < end:
            ready = select.select([fd, *([typed] if typed else [])], [], [], 0.5)[0]
            if fd in ready:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:                                 # the CLI closed its terminal
                    chunk = b""
                seen, ended = seen + chunk, not chunk
            elif typed and typed in ready:
                line = typed.readline()
                typed = typed if line else None
                os.write(fd, line.strip().encode() + b"\r")
            text = ESCAPES.sub(b"", seen)
            # only when the output pauses or ends: half a token must not be taken for a whole one
            if (ended or not ready) and (found := TOKEN.search(text)):
                _store(path, found.group())
                if (earlier := broker.credential()) != path:    # the one an earlier version kept in memory would win over this one
                    Path(earlier).unlink(missing_ok=True)
                return path
            if not shown and not ready and (address := ADDRESS.search(text)):
                shown = True
                say(f"If it does not open, use this address, then paste the code here:\n{address.group().decode()}")
    finally:
        if not ended:
            os.kill(pid, signal.SIGKILL)
        os.close(fd)
        os.waitpid(pid, 0)
    raise Failed("`claude setup-token` ended without a token" if ended else "nobody signed in in time")
