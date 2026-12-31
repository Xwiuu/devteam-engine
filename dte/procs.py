"""Process state and identity, from /proc. Ownership is an environment mark written at launch and inherited
by descendants. A process is signalled only through a pidfd, after its start time is re-checked."""
import os, select, signal, time
from dataclasses import dataclass


@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    start: int          # clock ticks since boot: with the pid, a unique identity
    argv: list
    cwd: str
    owner: str
    unit: str
    session: str = ""   # DTE_SESSION, only on the launched process (DTE_ROOT): descendants are not agents


def _stat(pid):
    with open(f"/proc/{pid}/stat", "rb") as f:
        fields = f.read().rsplit(b")", 1)[1].split()
    return fields[0], int(fields[1]), int(fields[19])


def _read(pid):
    state, ppid, start = _stat(pid)
    if state in (b"Z", b"X"):
        return None
    with open(f"/proc/{pid}/cmdline", "rb") as f:
        argv = f.read().split(b"\0")[:-1]
    env, cwd = {}, ""
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            raw = f.read()                      # read for every process of the host, several times a pass
        if b"DTE_" in raw:
            env = dict(e.split(b"=", 1) for e in raw.split(b"\0") if e.startswith(b"DTE_") and b"=" in e)
        cwd = os.readlink(f"/proc/{pid}/cwd")
    except PermissionError:
        pass                                    # another user's process: never ours
    return Proc(pid, ppid, start, [a.decode(errors="replace") for a in argv], cwd,
                env.get(b"DTE_OWNER", b"").decode(errors="replace"), env.get(b"DTE_UNIT", b"").decode(errors="replace"),
                env.get(b"DTE_SESSION", b"").decode(errors="replace") if env.get(b"DTE_ROOT") == str(pid).encode() else "")


class Snapshot:
    def __init__(self, table):
        self.table = table

    def owned(self, owner):
        return [p for p in self.table.values() if p.owner == owner and p.pid != os.getpid()]

    def unit(self, owner, unit):
        return [p for p in self.owned(owner) if p.unit == unit]

    def agents(self, owner, unit, session):
        """Independent process trees of this unit that name the session: 0 dead, 1 healthy, 2+ duplicated."""
        named = {p.pid: p for p in self.unit(owner, unit) if session in p.argv or p.session == session}
        return [p for p in named.values() if p.ppid not in named]

    def busy(self, owner, unit, session):
        """Does the agent of this session have something running that it started: a command, not its own wrappers or relay?"""
        def under(p):
            seen = set()
            while (p := self.table.get(p.ppid)) and p.pid not in seen:
                if session in p.argv:
                    return True
                seen.add(p.pid)
        return any(session not in p.argv and under(p) for p in self.unit(owner, unit))

    def unknown_inside(self, tree, owner):
        """Somebody else's processes working in our directory: reported, never signalled."""
        root = os.path.realpath(tree)
        return [p for p in self.table.values() if p.owner != owner and p.pid != os.getpid()
                and (p.cwd == root or p.cwd.startswith(root + os.sep))]


def snapshot():
    table = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                if p := _read(int(name)):
                    table[p.pid] = p
            except (FileNotFoundError, ProcessLookupError, PermissionError):
                continue
    return Snapshot(table)


def born(pid):
    try:
        state, _, start = _stat(pid)
    except (FileNotFoundError, ProcessLookupError):
        return None
    return None if state in (b"Z", b"X") else start


def _pin(p):
    """A pidfd for exactly this process, or None if that process is gone (even if its pid lives on)."""
    try:
        fd = os.pidfd_open(p.pid)
    except (ProcessLookupError, OSError):
        return None
    if born(p.pid) != p.start:
        os.close(fd)
        return None
    return fd


def terminate(targets, grace=5.0):
    """SIGTERM then SIGKILL; returns the targets still alive."""
    pinned = [(p, fd) for p in targets if (fd := _pin(p)) is not None]
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for _, fd in pinned:
            try:
                signal.pidfd_send_signal(fd, sig)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + grace
        while pinned and time.monotonic() < deadline:
            done = select.select([fd for _, fd in pinned], [], [], 0.1)[0]
            for _, fd in [x for x in pinned if x[1] in done]:
                os.close(fd)
            pinned = [x for x in pinned if x[1] not in done]
        if not pinned:
            break
    for _, fd in pinned:
        os.close(fd)
    return [p for p, _ in pinned]
