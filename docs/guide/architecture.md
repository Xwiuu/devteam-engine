# Architecture

```
you ── dte run | tui | status | ...                                   Python CLI
          │
   dte _serve ── Controller.tick() ── ledger (state.json, events.jsonl)   the only writer
        │              │      └── delivery: Git + frozen criteria          the only proof
        │              └── Herdr panes ── bubblewrap ── Claude Code ── worktree
        └── broker (Unix socket) ── model API                              the only way out

   dte-tui (Rust) ── reads ledger, events, transcripts, /proc              acts through `dte`
```

One Python process per project, standard library only. Each tick compares the ledger with Git, processes and panes, so restarting is
the same as continuing. Agents write only to their worktree and outbox; all of it is untrusted and checked.

## Two languages, one authority
The Rust side (`rust/core`, `rust/tui`) reads, and asks `dte` to act. It takes no lock, signals no process and writes nothing to the project itself. A rule is ported only when
something native needs it, and a differential test runs both versions on the same generated cases
(`tests/test_s22_native.py`: scheduler, glob overlap, admission, prices, token accounting). The controller, sandbox, broker, delivery
and missions stay in Python: they spend their time waiting for agents and Git, and rewriting the security boundary has no measured benefit.

## Modules
| Concern | Where |
|---|---|
| Scheduling, lifecycle, review, integration | `controller.py`, `scheduler.py`, `delivery.py`, `review.py` |
| Missions and planning checks | `mission.py`, `modes.py`, `preflight.py`, `research.py` |
| Isolation and credentials | `sandbox.py`, `guard.py`, `broker.py`, `policy.py`, `scrub.py` |
| Model ladder, memory, simulation, audit | `adaptive.py`, `memory.py`, `twin.py`, `assurance.py` |
| Records | `store.py`, `records.py`, `checkpoint.py`, `context.py` |
| Native reader; interface | `rust/core/src/world.rs`; `rust/tui/src/{crew,sprites,view,app}.rs` |
