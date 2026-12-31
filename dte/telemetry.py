"""What this project is using now, from /proc. Memory is PSS (pages actually resident, shared ones divided among
their users), never the virtual size a process merely reserved. No history is kept and nothing leaves the host."""
import os
from . import procs, resources

GROUPS = ("controller", "herdr", "agents", "children", "review", "verify")
TICK = os.sysconf("SC_CLK_TCK")


def _used(pid):
    """(MiB, CPU seconds) of one live process, or None."""
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            fields = f.read().rsplit(b")", 1)[1].split()
        cpu = (int(fields[11]) + int(fields[12])) / TICK
        for name, key in (("smaps_rollup", "Pss:"), ("status", "VmRSS:")):
            try:
                with open(f"/proc/{pid}/{name}") as f:
                    for line in f:
                        if line.startswith(key):
                            return int(line.split()[1]) / 1024, cpu
            except PermissionError:
                continue
    except (FileNotFoundError, ProcessLookupError):
        pass
    return None


def _wrapper(p):
    return bool(p.argv) and os.path.basename(p.argv[0]) == "bwrap"      # the confinement, not the agent


def sample(owner, session, controller=None, reviewing=False):
    table = procs.snapshot().table
    groups = {g: {"processes": 0, "mib": 0.0, "cpu_s": 0.0} for g in GROUPS}
    workers = set()
    for p in table.values():
        parent = table.get(p.ppid)
        if p.pid == controller:
            group = "controller"
        elif p.argv and os.path.basename(p.argv[0]) == "herdr" and session in p.argv:
            group = "herdr"
        elif p.owner != owner or p.pid == os.getpid():
            continue
        elif p.unit == "verify":
            group = "verify"
        elif p.unit == "PE" and reviewing:
            group = "review"
        else:                                   # what an agent started (builds, tests, tools) is "children"
            while parent and parent.owner == owner and parent.unit == p.unit and _wrapper(parent):
                parent = table.get(parent.ppid)
            group = "children" if parent and parent.owner == owner and parent.unit == p.unit else "agents"
            if p.unit.startswith("w-"):
                workers.add(p.unit)
        if used := _used(p.pid):
            g = groups[group]
            g["processes"] += 1
            g["mib"] += used[0]
            g["cpu_s"] += used[1]
    return {"workers": len(workers), "groups": {n: {k: round(v, 2) for k, v in g.items()} for n, g in groups.items()}}


def host():
    info = {}
    for line in resources._first("/proc/meminfo").splitlines():
        key, _, rest = line.partition(":")
        info[key] = int(rest.split()[0]) // 1024
    return {"available_mib": resources.available_mib(), "swap_total_mib": info.get("SwapTotal"),
            "swap_used_mib": info["SwapTotal"] - info["SwapFree"] if "SwapTotal" in info else None,
            "pressure": resources.pressure(), "load_per_cpu": resources.load_per_cpu(), "cpus": os.cpu_count()}
