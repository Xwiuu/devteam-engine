"""Minimum resource protection. The ceiling is a ceiling, not a target; missing memory readings deny."""
import os

DEFAULT_WORKERS, MAX_WORKERS = 3, 6
PER_WORKER_MIB, RESERVE_MIB, PRESSURE_LIMIT = 600, 2048, 20.0
LOAD_LIMIT = 1.5                                # 1 min load per CPU
# after a refusal, admission reopens only this far inside the limits: no flapping around a threshold
PRESSURE_MARGIN, LOAD_MARGIN, MEMORY_MARGIN_MIB = 10.0, 0.3, 300


def check_max(n):
    if not 1 <= n <= MAX_WORKERS:
        raise ValueError(f"max workers must be 1..{MAX_WORKERS}")
    return n


def _first(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def available_mib():
    """Host MemAvailable, narrowed by the cgroup limit when there is one."""
    found = [int(line.split()[1]) // 1024 for line in _first("/proc/meminfo").splitlines()
             if line.startswith("MemAvailable:")]
    limit, used = _first("/sys/fs/cgroup/memory.max").strip(), _first("/sys/fs/cgroup/memory.current").strip()
    if found and limit.isdigit() and used.isdigit():
        found.append((int(limit) - int(used)) // 1048576)
    return min(found) if found else None


def pressure():
    text = _first("/proc/pressure/memory")
    for field in text.split("\n")[0].split():
        if field.startswith("avg10="):
            return float(field[6:])
    return None


def load_per_cpu():
    try:
        return os.getloadavg()[0] / (os.cpu_count() or 1)
    except OSError:
        return None


def admit(running, maximum, available, psi, per_worker=PER_WORKER_MIB, reserve=RESERVE_MIB, load=None, spare=0,
          tight=False):
    """`spare` is memory that must remain for someone else (the reviewer); `tight` means the last answer was no."""
    if running >= maximum:
        return False, f"worker ceiling reached ({maximum})"
    if available is None or psi is None:
        return False, "memory readings unknown"
    if psi > PRESSURE_LIMIT - PRESSURE_MARGIN * tight:
        return False, f"memory pressure {psi:.0f}% > {PRESSURE_LIMIT - PRESSURE_MARGIN * tight:.0f}%"
    if load is not None and load > LOAD_LIMIT - LOAD_MARGIN * tight:
        return False, f"cpu load {load:.1f} per core > {LOAD_LIMIT - LOAD_MARGIN * tight:.1f}"
    need = reserve + per_worker + spare + MEMORY_MARGIN_MIB * tight
    if available < need:
        return False, f"memory low: {available} MiB available, need {need}"
    return True, ""
