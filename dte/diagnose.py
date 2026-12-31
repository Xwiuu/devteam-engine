"""What an operator needs to see: resources, workers, what is blocked and what to do, tokens, budgets, providers."""
import time
from . import budget, providers, telemetry, tokens

# first match wins: (text in the reason, what a person can do)
HINTS = (("memory", "close other programs or lower `--max-workers`; admission reopens by itself"),
         ("cpu load", "wait for builds to finish; admission reopens by itself"),
         ("budget", "see `dte budget`; raise it, then `dte task resume {tid}`"),
         ("review", "`dte attach` and answer the PE pane, or record a verdict: `dte review {tid} --decision ... --note ...`"),
         ("dialog", "`dte attach`: a permission or trust confirmation is yours to give, DTE never answers it"),
         ("stalled", "`dte attach`: the CLI may sit on a startup, trust or provider dialog the terminal cannot detect"),
         ("marked down", "fix the provider, then `dte provider reset <name>`"),
         ("PROJECT_LIMIT", "this project's own ceiling: raise api_max_usd, api_max_tokens or api_max_requests with `dte policy set`, "
                           "`dte stop`, `dte provider reset claude`, `dte start`"),
         ("AUTH", "Claude: `dte login`; others: their own login. Then `dte provider reset <name>`"))


def hint(reason, tid=""):
    return next((text.format(tid=tid) for word, text in HINTS if word.lower() in reason.lower()), "")


def blocks(data):
    out = []
    found = [("admission", data.get("admission", ""), "")]
    found += [(tid, t.get("attention") or t.get("waiting", ""), tid) for tid, t in data["tasks"].items()
              if t["task"] != "DONE"]
    for name, reason, tid in found:
        if reason:
            out.append(f"  {name}: {reason[:160]}")
            if what := hint(reason, tid):
                out.append(f"      -> {what}")
    return out


def report(data, state, owner, session, controller, adapters):
    host = telemetry.host()
    used = telemetry.sample(owner, session, controller=controller, reviewing=bool(data.get("reviewing")))
    lines = [f"host: {host['available_mib']} MiB available, swap {host['swap_used_mib']}/{host['swap_total_mib']} MiB, "
             f"memory pressure {host['pressure']}, load/cpu {host['load_per_cpu']:.2f} ({host['cpus']} cpus)",
             "processes: (memory is PSS in use)"]
    lines += [f"  {name:10} {g['processes']:3} processes {g['mib']:8.0f} MiB {g['cpu_s']:8.1f} cpu s"
              for name, g in used["groups"].items()]
    lines.append(f"workers: {used['workers']} active")
    for tid, t in data["tasks"].items():
        if first := t.get("first_started"):
            end = t.get("done_at") or time.time()
            lines.append(f"  {tid}: {t['task']}, {end - first:.0f} s elapsed, review {t.get('review_s', 0):.0f} s, "
                         f"integration {t.get('integration_s', 0):.1f} s")
    lines += ["blocks:", *(blocks(data) or ["  none"])]
    account = tokens.account(data, adapters)
    lines.append("tokens (as reported by providers; '-' means not reported):")
    for kind, found in account.items():
        lines += [f"  {kind[:-1]} {name}: {tokens.figures(entry)}" for name, entry in found.items()] or [f"  {kind}: none"]
    limits = budget.load(state)
    lines.append("budgets: " + (", ".join(f"{k}={v}" for k, v in limits.items()) or "none set"))
    lines.append("providers:")
    down = data.get("down", {})
    for name, cfg in providers.load(state).items():
        entry = down.get(name)
        current = entry and (entry["until"] is None or entry["until"] > time.time())
        lines.append(f"  {name}: " + ("not authorized" if not cfg["authorized"]
                                      else f"down: {entry['class']}" if current else "authorized"))
    return "\n".join(lines)
