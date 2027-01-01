"""Which provider runs a task. Pure: eligibility with a reason for each refusal, then a fixed order."""
from dataclasses import dataclass
from . import resources


@dataclass(frozen=True)
class Candidate:
    name: str
    config: dict
    capabilities: frozenset
    available: bool
    why_unavailable: str = ""


def refusal(c, needs, down={}, running={}, used={}, available_mib=None):
    cfg = c.config
    if not cfg.get("authorized"):
        return "not authorized"
    if not c.available:
        return c.why_unavailable or "unavailable"
    if missing := sorted(needs - c.capabilities):
        return f"lacks {', '.join(missing)}"
    if c.name in down:
        return f"marked down: {down[c.name]}"
    if (limit := cfg.get("max_workers")) is not None and running.get(c.name, 0) >= limit:
        return f"concurrency limit ({limit})"
    if (budget := cfg.get("budget_output_tokens")) is not None:
        if used.get(c.name) is None:
            return "budget set but usage is not measurable"
        if used[c.name] >= budget:
            return f"budget exhausted ({used[c.name]}/{budget} output tokens)"
    if available_mib is not None:
        need = cfg.get("memory_mib", resources.PER_WORKER_MIB)
        if need > resources.PER_WORKER_MIB and available_mib - need < resources.RESERVE_MIB:
            return f"needs {need} MiB above the reserve"
    return ""


def route(candidates, needs=frozenset({"worker"}), down={}, running={}, used={}, history={}, available_mib=None,
          exclude=(), failover=False):
    """(provider name or None, {name: why not})."""
    why, eligible = {}, []
    for c in candidates:
        if c.name in exclude:
            continue
        if no := refusal(c, set(needs), down, running, used, available_mib):
            why[c.name] = no
        else:
            eligible.append(c)
    if not eligible:
        return None, why
    rank = lambda c: (c.config.get("fallback_rank", 10 ** 6) if failover else 0, c.config.get("priority", 100))
    best = min(map(rank, eligible))
    group = [c.name for c in eligible if rank(c) == best]
    seen = {n: history.get(n, {}) for n in group}
    total = {n: h.get("integrated", 0) + h.get("failed", 0) for n, h in seen.items()}
    if len(group) > 1 and all(total.values()):
        group.sort(key=lambda n: -seen[n].get("integrated", 0) / total[n])
    return group[0], why
