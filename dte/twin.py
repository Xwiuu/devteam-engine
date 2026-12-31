"""A twin of the ledger that can be run forward: the same scheduler decides, time is simulated, nothing is started or
written. It answers "what would N workers change?" and "what holds the end back?".

Durations are this project's own finished tasks (median); without any, a task counts as 1 step and the answer is about
order, not time. One reviewer and one integration at a time, as in the controller. Not modelled: refusals, corrections,
provider limits, memory."""
import heapq, statistics

from . import resources, scheduler


def durations(tasks):
    """(seconds of work, seconds of review and integration, tasks measured), or None when nothing was measured."""
    found = []
    for t in tasks.values():
        if t.get("first_started") is not None and t.get("done_at") is not None:
            after = t.get("review_s", 0) + t.get("integration_s", 0)
            found.append((max(t["done_at"] - t["first_started"] - after, 0), after))
    if not found:
        return None
    return statistics.median(w for w, _ in found), statistics.median(a for _, a in found), len(found)


def run(tasks, workers, work, after):
    """[(task, start, end)] of everything unfinished, from now. Running tasks start over: how far they are is unknown."""
    left = {tid: {**t, "task": "PENDING" if t["task"] == "RUNNING" else t["task"], "delivery": "NONE" if t["task"] == "RUNNING" else t["delivery"],
                  "held": False, "stuck": ""} for tid, t in tasks.items()}
    now, reviewer, busy, events, out = 0.0, 0.0, 0, [], []
    while True:
        for tid in scheduler.ready(left)[0][:max(workers - busy, 0)]:
            left[tid]["task"], busy = "RUNNING", busy + 1
            out.append([tid, now, None])
            heapq.heappush(events, (now + work, 0, tid))
        if not events:
            return [tuple(x) for x in out], sorted(tid for tid, t in left.items() if t["task"] == "PENDING")
        now, kind, tid = heapq.heappop(events)
        if kind == 0:                           # handed off: the worker is free, the review waits for its turn
            busy -= 1
            left[tid]["delivery"] = "VERIFIED"
            reviewer = max(reviewer, now) + after
            heapq.heappush(events, (reviewer, 1, tid))
        else:
            left[tid].update(task="DONE", delivery="INTEGRATED")
            next(x for x in out if x[0] == tid)[2] = now


def chain(tasks):
    """The longest line of unfinished tasks that wait for one another: no number of workers shortens it."""
    memo = {}
    bad = scheduler.problems(tasks)

    def longest(tid):
        if tid not in memo:
            before = max((longest(d) for d in tasks[tid]["deps"] if tasks[d]["task"] in ("PENDING", "RUNNING")), key=len, default=[])
            memo[tid] = [*before, tid]
        return memo[tid]
    return max((longest(tid) for tid, t in tasks.items() if t["task"] in ("PENDING", "RUNNING") and tid not in bad), key=len, default=[])


def collect(tasks, ceiling):
    measured = durations(tasks)
    work, after, n = measured or (1.0, 0.0, 0)
    found = {}
    for workers in range(1, resources.MAX_WORKERS + 1):
        plan, never = run(tasks, workers, work, after)
        found[workers] = max((end for _, _, end in plan), default=0.0)
    plan, never = run(tasks, ceiling, work, after)
    return {"unit": "seconds" if measured else "steps", "measured_tasks": n, "work": work, "after": after, "ceiling": ceiling,
            "makespan": found, "plan": [dict(zip(("task", "start", "end"), x)) for x in plan], "never": never, "chain": chain(tasks)}


def render(r):
    if not r["plan"] and not r["never"]:
        return "twin: nothing is left to run"
    unit = "s" if r["unit"] == "seconds" else " steps"
    basis = (f"each task takes the median of {r['measured_tasks']} finished here: {r['work']:.0f} s of work, {r['after']:.0f} s of review "
             f"and integration" + (" (small sample)" if r["measured_tasks"] < 5 else "")) if unit == "s" else \
        "no finished task to learn from: 1 step each, so this is order, not time"
    out = [f"twin: a simulation with the real scheduler; {basis}", "not modelled: refusals, corrections, provider limits, memory", ""]
    best = min(r["makespan"].values())
    smallest = min(w for w, m in r["makespan"].items() if m <= best)
    out += [f"  {w} worker(s): {m:.0f}{unit}" + (" <- ceiling now" if w == r["ceiling"] else "") + (" <- more adds nothing" if w == smallest else "")
            for w, m in r["makespan"].items()]
    out += ["", f"with {r['ceiling']} worker(s):"] + [f"  {x['task']:12} {x['start']:>7.0f} -> {x['end']:.0f}{unit}" for x in r["plan"]]
    if len(r["chain"]) > 1:
        out.append(f"longest chain: {' > '.join(r['chain'])}")
    if r["never"]:
        out.append(f"can never start as recorded: {', '.join(r['never'])}")
    return "\n".join(out)
