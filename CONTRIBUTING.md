# Contributing

Reports of defects are welcome, and so are small fixes with a test. This is a release candidate with its features frozen: open an issue before
writing anything larger. Contributions are accepted under the [Apache License 2.0](LICENSE), as its section 5 says.

## Set up
Python 3.11+ with `pytest`, Git, bubblewrap, `sshd` (for the remote tests) and Rust 1.88+. No Python package is needed at run time.
```sh
(cd rust && cargo build --release)
tests/run.sh                          # unit tests, in parallel; SLOW=1 lists the slowest parts
(cd rust && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test && cargo deny check)
tests/integration/run.sh              # real Herdr in containers, simulated agents; needs podman; see below
```
No test calls a real model. The integration suite starts from a base image, `localhost/dte-s01`, that is not published yet: for now only the
maintainer can run it. Comments that cite `docs/dte-s*`, `docs/bench` or `lab/` refer to internal records that are not published either.

## Rules
- A test that fails first, then the change. A defect gets a test that shows it.
- One authority: only the Python controller writes a project's state. Native code reads.
- Changing a rule that exists in both languages means changing both; the differential test must cover the change.
- Never weaken the sandbox, a gate or the handling of credentials to make something pass.
- Never show a figure nobody measured. Use `-`, and say what is missing.
- Everything an agent writes is untrusted: validate it, and strip control characters before printing it.
- No new dependency without a reason the standard library cannot meet.
- Measured, simulated and assumed are different words. Say which one applies.
