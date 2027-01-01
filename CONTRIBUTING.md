# Contributing

Thank you for looking. Features are frozen while the engine is a release candidate, so these help the most:

- **Platform reports.** Did `dte doctor` and `dte tui --demo` work on your distribution and terminal?
- **Defects**, with the smallest steps that show them.
- **Small fixes with a test**, and corrections to the documentation.

Open an issue before writing anything larger. The labels [`good first issue`](https://github.com/Xwiuu/devteam-engine/labels/good%20first%20issue) and
[`help wanted`](https://github.com/Xwiuu/devteam-engine/labels/help%20wanted) mark what is free to take. English or Portuguese are both fine.
Contributions are accepted under the [Apache License 2.0](LICENSE), as its section 5 says, and everyone follows the [code of conduct](CODE_OF_CONDUCT.md).

## Set up
Python 3.11+ with `pytest`, Git, bubblewrap, `sshd` (for the remote tests), Rust 1.88+ with `clippy` and `rustfmt`, and [cargo-deny](https://github.com/EmbarkStudios/cargo-deny). No Python package is needed at run time.
```sh
(cd rust && cargo build --release)
tests/run.sh                          # unit tests, in parallel; SLOW=1 lists the slowest parts
(cd rust && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test && cargo deny check)
tests/integration/run.sh              # real Herdr in containers, simulated agents; needs podman; see below
```
No test calls a real model, so none of this costs you anything. The integration suite starts from a base image, `localhost/dte-s01`, that is not published yet:
for now only the maintainer can run it. Comments that cite `docs/dte-s*` or `docs/bench` refer to internal records that are not published.
`lab/` holds the container files, but not the sources that the base image is built from.
[Architecture](docs/guide/architecture.md) says where each concern lives. The images of the README are drawn by `site/tools/github.mjs`, on the branch `web-02`.

## Rules
- A test that fails first, then the change. A defect gets a test that shows it.
- One authority: only the Python controller writes a project's state. Native code reads.
- Changing a rule that exists in both languages means changing both; the differential test must cover the change.
- Never weaken the sandbox, a gate or the handling of credentials to make something pass.
- Never show a figure nobody measured. Use `-`, and say what is missing.
- Everything an agent writes is untrusted: validate it, and strip control characters before printing it.
- No new dependency without a reason the standard library cannot meet.
- Measured, simulated and assumed are different words. Say which one applies.

## Pull requests
One subject each, with CI green. Start the title with its kind, such as `fix:`, `docs:` or `test:`, and add user-visible changes to `Unreleased` in the [changelog](CHANGELOG.md).

**Using an AI assistant is fine**, and this project was built with one. Say so in the pull request, and send only what you have read, understood and run yourself.
An agent saying "done" proves nothing here either.
