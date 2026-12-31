# DEVTEAM ENGINE 3.0.0rc10

**Experimental release candidate.** Autonomous delivery is not qualified. It works on Linux x86-64 with Claude Code; read [what is proven and what is not](limitations.md) first.

**Highlights**
- **Command Center** (`dte tui`): watch the team work, with real figures or none. `dte tui --demo` shows it without a project.
- **Adaptive engineering**, off by default: a ladder of models by risk and record, and lessons from earlier refusals.
- `dte twin` simulates the plan; `dte assurance` audits the record.
- Everything 2.0 had: frozen acceptance criteria, a sandbox per agent, no network, a broker that keeps the credential, recovery after a crash.

**Install**
```sh
sha256sum -c dte-3.0.0rc10.tar.gz.sha256
tar xzf dte-3.0.0rc10.tar.gz && ./dte-3.0.0rc10/install.sh
```
**Upgrading from 2.0**: stop your projects (`dte stop`), install, start again. Records are read as they are. To try it beside 2.0 use
`install.sh --prefix DIR`, and never run both versions on the same project at once.

**Known limits**: no real mission has run with this version. The last one, with rc9, stopped at a permission question after the code was done; rc10 fixes that, shown only with a fake model. The new final decision was tested only with simulated agents; read the diff before you merge; agents have no network; one mission at a time; it takes longer than a single Claude Code session. The full list is in
[limitations](limitations.md).
