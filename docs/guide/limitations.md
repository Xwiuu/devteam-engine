# What is proven, simulated and pending

| Area | State | Basis |
|---|---|---|
| 2.0 engine: plan, parallel work, gates, review, final decision | One real mission completed end to end with a small model (Haiku), two workers | recorded run, 2.0.0rc1 |
| **3.1.0rc4, this version**: one small real mission | From an empty folder, through the Command Center, with a team chosen role by role: Claude Opus chose Python and decided, Claude Sonnet planned, Codex wrote the code and reviewed the correction. The first final decision was NO GO for a real defect (a file name that begins with `-`); a second task corrected it; `GO` after 5 minutes, **with nobody stepping in**, on subscriptions only. It ran before the corrections of the independent review, which have tests with simulated agents. One small mission does not qualify larger ones | recorded run |
| Limits of the plans | Read for real: Claude from its answers, Codex from `codex app-server`, without using a model. **Reaching a limit, the substitute taking over and the pause until the renewal: simulated only** | `tests/test_s39_subscription.py`, `tests/test_failover.py` |
| No extra charge | API keys, credits, fast mode and models billed apart are refused, and Claude stops at 98%. **No account was ever driven to its limit.** If extra usage is on in the Claude account, only turning it off there is a guarantee | `tests/test_s39_subscription.py` |
| Languages | Python, Node (Vitest, Jest, Mocha), Go, Rust, Maven, Gradle, PHPUnit, Dart and Flutter: real tools, in the sandbox, without network, on small projects. Missions: Python (real); Python and Node (simulated) | `tests/test_s38_languages.py` |
| 3.1.0rc3 | rc2 with a guided Command Center. Five first-time situations reach a first mission, or resume one, from the screen alone, with stand-in programs. No real mission ran with it | `tests/test_s37_guide.py`, recorded runs |
| 3.1.0rc2 | rc1 with the faults found by its real mission fixed. No real mission ran with it | `tests/test_s36_home.py` |
| 3.1.0rc1, one small real mission | In Python, through the Command Center: specification by Claude Opus, code by Codex, final decision by Claude Sonnet, `GO` in 7 minutes, US$ 0.49 of Claude counted by the broker. **Not by itself**: a cost cap cut the first final decision, and the operator changed the model. Not shown: Opus deciding, Sonnet as Principal Engineer or reviewer, a substitute taking over with real models | recorded run |
| 3.1 flow | From an empty folder to a delivery candidate through the Command Center, in Python and in Node, and a provider replaced in the middle of a task: all with simulated agents | `tests/integration`, parts 1 to 8 |
| Antigravity, OpenCode, Kilo, Kimi | Stand-ins that speak the output their vendors document. **Never with a real model through DTE**; no sign-in was tried. What they say of their installation and login was seen for real | `tests/test_s33_providers.py`, [Providers](providers.md) |
| 3.0.0rc10 | rc9 with one fix: the permission question that stopped it is refused instead of asked, shown by replaying the same command in the real Claude Code with a fake model. **No real mission has run with it** | `tests/test_s09r1_network.py`, recorded replay |
| 3.0.0rc9 | Every answer that stopped an earlier mission was replayed with simulated agents, and through the real Claude Code with a fake model. **No real mission has finished with it.** In the one that ran, the form of the specification was corrected by itself and the code passed all 113 hidden tests, but the final decision stopped at a permission question of Claude Code and never came | recorded run, `tests/test_bench08_answers.py` |
| 3.0.0rc8 on a benchmark task (Haiku) | **Did not finish.** The planner wrote its plan in the wrong form twice, and the mission stopped before any code. The new final decision and the reuse of test runs were tested only with simulated agents | recorded run, `tests/test_bench07_final_gate.py` |
| 3.0.0rc6 on the same task | Finished by itself in 25 minutes and passed all 113 hidden tests, but **its final gate approved a small requirement defect that it had noticed itself**: a rare block of addresses was refused instead of accepted. Its own tests caught 8 of 9 planted defects. rc8 changes how that is decided. Read the diff before you merge | recorded run |
| 3.0.0rc6 on a small invented project (Haiku), two workers | Finished with a `GO` after the controller and a worker were killed, and the controller again during a review | recorded run |
| Earlier 3.0 candidates | rc1, rc3 and rc5 each failed to finish a real mission. Those causes are fixed; each fix has a test | recorded runs |
| Compared with Claude Code alone, on one task | 15% cheaper at list price, 2.7 times as long, no better quality shown (3.0.0rc6) | one run each |
| Command Center | Checked against its sources every 15 s of a real mission; opens the agents' real terminals and comes back. Other terminals and fonts: not tested | recorded run, `tests/test_s23_tui.py`, integration |
| Context percentage | Seen from real sessions. It is Claude Code's own figure, shown as reported; it does not equal tokens divided by the reported window | recorded run, `tests/test_s24_telemetry.py` |
| Subscription limits | Seen from real responses, and shown only when reported. The header names are observed convention, not a documented contract | same |
| A home directory that is a Git repository | Refused as a project, with its worktrees and submodules. **Not recognised** when a folder above your home is also mounted somewhere else and DTE is run through that other path | `tests/test_s36_home.py` |
| Cost of other providers, with `subscription_only off` | **Not measured and not limited in US$.** `api_max_usd` covers Claude only. Output tokens can be capped as the provider's own session reports them | `tests/test_s33_providers.py` |
| Model ladder and lesson recall | Rules tested; **benefit not measured** | `tests/test_s25_adaptive.py` |
| Memory search | Lexical, not embeddings | |
| Plan simulation | Ignores refusals, corrections, provider limits and memory; its predictions were not compared with later runs | |
| Checks on another machine (`dte remote`) | Local throwaway `sshd` only. Agents are never distributed | |
| GitHub: CI, pull requests, releases | CI runs on GitHub: unit tests, Rust checks, licences and advisories. The integration suite runs only on the maintainer's machine. `dte issue` and `dte release` opened issues and a pull request in a test repository; their merge, tag and release steps never ran | |
| Platforms | Linux x86-64, one Fedora host | |
| External security audit | None. Reviews by separate agent sessions: two before 3.1.0rc1, one before rc2, one in two passes before rc3, one before rc4; their findings are in the changes | |

**Herdr's first run.** The first time you open an agent's terminal, Herdr greets you and then offers to install integrations for every coding agent it finds.
Leave that screen with Esc. Installing changes the settings of those agents in your home directory, and DTE refuses to start while the Claude one is
there; `herdr integration uninstall claude` undoes it.

**Recoveries.** Work cut off by the death of the controller goes on as soon as you run `dte start`. A lost connection is noticed after about a minute and
retried after five. A reviewer or planner that stops without answering is asked again after two minutes. Repeating a lost review from scratch was tested only
with simulated agents.

**The final decision.** It has to answer for each item of your own words, and any departure it reports refuses the work. The controller does not judge content:
a departure that no agent notices is not found. When a task already integrated has a frozen check that demands something your words forbid, the correction cannot be
integrated and the mission stops.

**A key pressed while the window is being resized** may do nothing in the Command Center until you press another one: crossterm 0.29 holds it back.

**A Command Center whose terminal disappears** without closing the session can stay behind and keep one core busy. Cause: a loop in crossterm 0.29 that does not end when
the terminal returns nothing. Closing a normal terminal window ends it. See [troubleshooting](troubleshooting.md#command-center).

**Permission questions.** In a trusted repository with the agents' network closed, Claude Code refuses what it would otherwise ask about, and the agent has to find another way.
With `agent_network on`, or in a repository that is not trusted, it still asks: a planner or the CTO then waits for you in its terminal, with a hint only after 45 minutes.
Read the command before you answer.

**An answer in the wrong form.** Claude Code corrects the form of a specification or a plan with the agent, and the controller checks it again. If it is still wrong, the same
session is asked up to twice more, and then the mission is `BLOCKED`; `dte retry` asks again. A final decision that cannot be read refuses the candidate when it reports a departure.
If DTE dies in the middle of such a recovery, one try may be counted twice. While a specification or a plan is being written its pane shows only a notice.

**Time.** The project's own tests run for every new commit, and again without the change to show that new tests fail. A run that passed is not repeated on the same
commit, so a test that fails only now and then may be seen once instead of twice. With a slow test suite, this is most of the wait.

Design limits: one mission at a time; no network for agents, so dependencies must already be installed; the order of the roles' substitutes is yours, not learned.
