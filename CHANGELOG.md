# Changes

Newest first, in the spirit of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions are written as Python writes them: `3.0.0rc10` is the tenth candidate for 3.0.0.

## 3.1.0rc4 (2027-01-02, experimental)
Subscriptions first. One small real mission went by itself from an empty folder to `GO`, with Claude and Codex. Antigravity and Kimi were detected for real, but never worked with a real model.

**New**
- Only the subscriptions you are signed in to are used: no API key, no credits, no automatic extra usage. What cannot be assured is refused, with the reason on the screen.
- The team is chosen role by role, from the agents this computer has, each with its state, model and substitute. "Save as default team" gives it to every new project.
- The language, or several, and the real test commands are found in the project's files: now also Vitest, Jest, Mocha, Maven, Gradle, PHPUnit, Pest, Dart and Flutter. In an empty folder you describe the mission and the CTO chooses.
- Usage shows each plan's limits, what is left, when it renews, tokens, context, memory and CPU.
- At the limit of a plan a substitute takes over, or the work is kept and goes on by itself at the renewal.

**Changed**
- No dollar figure, price estimate or spending question in the default flow. A ceiling set in an earlier version still holds, and Setup offers to remove it.
- The presets Economy, Balanced and Maximum quality are no longer part of the first steps.
- The token of `dte login` is kept in `~/.local/state/dte/logins/claude/`, private and out of every sandbox, and survives a reboot. One made by an earlier version serves until then.
- OpenCode and Kilo are refused unless `dte policy set subscription_only off`.
- Packages already downloaded are shown to the agents only for the tools the project uses.

**Fixed**
- `dte start` no longer waits for an advice role whose program does not stay open.
- A mission that is refused leaves the project's settings as they were.

## 3.1.0rc3 (2027-01-01, experimental)
The Command Center can be used without reading anything first. Tested with simulated agents only; no real mission has run with this version.

**New**
- `dte tui` looks at the folder and asks for what is missing, one question at a time, until a mission can start. A project of an earlier version keeps its settings.
- The Overview asks "What are we building today?" and takes the text there. Before anything starts it shows the team, the spending limit and the risks.
- Team presets: Economy, Balanced, Maximum quality, or your own. A preset of yours with one of these names is kept.
- `Ctrl+P` finds every command; buttons, menus and the right button of the mouse do the same as the keys. Each screen says what the next step is.
- An interrupted mission shows a button to resume it. A failure says what happened and offers what solves it.
- Codex models are read from the list its own program keeps on this computer.

**Fixed**
- A refused sign-in says why instead of closing at once.

**Changed**
- Missing programs, and limits that systemd cannot apply, are told in Setup instead of when the team starts.
- The ceilings `api_max_usd`, `api_max_tokens` and `api_max_requests` apply to a running team at its next pass. They used to wait for the next `dte start`. Stop your teams before you upgrade: one started by an earlier version goes on as before.
- The first use of a provider whose login an agent can read is always asked about, and so is removing a spending limit.
- `Esc` no longer leaves the Command Center: `q` does, or `Ctrl+C` while writing.

## 3.1.0rc2 (2027-01-01, experimental)
Fixes what the first real mission of rc1 found. Tested with simulated agents only; no real mission has run with this version.

**Fixed**
- **If your home directory is a Git repository, an empty folder inside it was taken for that repository.** rc1 registered it, and its Setup offered to trust it. A repository that is or contains your home is now refused by the Command Center, every command and the controller, and the folder is offered a repository of its own. So are linked worktrees and submodules of that repository. Setting up a project never changes the one of your home. If an earlier version registered it, `dte stop` and `dte trust --revoke` still work there; stopping a task that is running there saves its work as a reference in that repository.
- `GIT_DIR` and similar variables in the shell no longer choose the repository: the folder does.
- After a change of team, the notice shows that change, not the line of another role.
- `dte start` no longer reports a failure when the controller works and some roles open late, and idle roles open although their provider is paused.

**Changed**
- Setup, and `dte trust` in a terminal, show the full path of the folder and ask before trusting it.
- A question that does not fit in the window cannot be answered with yes until it is enlarged.
- The spending limit can be set in the Command Center. Team, Setup and Usage say which providers' cost is neither measured nor limited: all but Claude.

## 3.1.0rc1 (2027-01-01, experimental)
Tested with simulated agents only. No real mission has run with this version, and no provider other than Claude has worked in it with a real model.

**New**
- The Command Center is the way in: it creates or opens a project, walks through tests, trust, sign-in and team, takes the mission in an editor that accepts long pastes, shows the CTO's questions and sends your answers.
- A project without tests, or an empty folder, can begin: the first task has to bring tests, and the final gate counts those that ran. Nothing is approved with zero tests.
- Each role can have its own provider, model and up to three substitutes, with presets. Codex, Antigravity, OpenCode, Kilo and Kimi run in the sandbox with a list of addresses each. See [Providers and team](docs/guide/providers.md).
- A substitute takes over after a quota, an error, a refused login or a full context, on the same branch, once every process of the previous agent is gone. One whose login is less protected needs your consent first.
- Node projects get a DevOps check, and can finish a mission.

**Fixed**
- An answer to the CTO longer than 2,000 characters was cut without a word. It is now accepted up to 20,000 and refused beyond.
- The environment `dte` was started with could be read from inside the sandbox, in `/proc`.
- Reading a file an agent wrote could hang the controller, and an agent could exhaust the broker's connections.
- Figures nobody reported show as `N/A`, not as zero.

**Documentation**
- New README in English and Portuguese, guides for installation and troubleshooting, a documentation index, support page, code of conduct, and forms for issues and pull requests. The engine is the same as in rc10.
- The release notes live in the releases and here; the separate copy is gone.

## 3.0.0rc10 (2026-12-31, experimental)
**Fixed**
- Agents working without a person no longer stop at a permission question of Claude Code: what it would ask about is refused, and the agent goes on another way. rc9 lost its only real mission to such a question. Shown with the real Claude Code and a fake model; no real mission has run since.

**Changed**
- Licensed under the Apache License 2.0.

## 3.0.0rc9 (2026-12-30, local, not published)
**Known fault**
- The final decision can stop for ever at a permission question of Claude Code. It ended the only real mission of this version, after the code was done. Fixed in rc10.

**Fixed**
- Specifications and plans go through Claude Code's own structured output, which corrects a wrong form with the agent, in the same session. The controller checks every answer again against the same schema. rc8 lost a mission to one misplaced brace.
- An answer in the wrong form is sent back with the line, the column and the cause, or the exact field, to the session that wrote it. That happens at most twice per phase and uses up no try of the plan itself.
- A final decision that cannot be read still refuses the candidate when it reports a departure. A key given twice in an answer is refused; the last one used to win without a word.
- Requirements beyond 30, or longer than 1,000 characters, are refused with the reason. They used to be cut without a word.

**Changed**
- While the specification or the plan is being written, its pane shows only a notice. Where commands need your approval, the old way is kept.

## 3.0.0rc8 (2026-12-30, local, not published)
**Fixed**
- The final decision answers to your own words, item by item, and not only to the specification an agent wrote from them. rc6 approved a defect because its specification, its tests and its review shared one mistake.
- Any departure from what you asked that the decision itself reports refuses the candidate, whatever the agent thinks of its size. It stays open until a later decision shows that it is settled. If no change is planned for it, you decide.
- An acceptance item that contradicts your words can be withdrawn, only together with a refusal.
- What a reviewer remarked without blocking now reaches the final decision, which has to answer it.
- A mission longer than 4,000 characters is refused. It used to be cut without a word.

**Faster**
- A test run that passed is not repeated on the same commit, with the same command, files and environment. A task's own checks and commands you configured always run.

## 3.0.0rc7 (2026-12-30, local, not published)
**Fixed**
- `dte remote`: a signal in the instant the temporary directory is made no longer leaves it on the other machine while saying it was cleaned.

Otherwise the same as rc6, the version used in the recorded runs.

## 3.0.0rc6 (2026-12-30, local, not published)
**Fixed**
- The final decision is given everything the controller's gates prove about that exact commit: the test command and the checks of every task. It used to refuse correct work for evidence that only the controller had.
- Workers and reviewers can read the mission's requirements, which plans refer to by number.

## 3.0.0rc5 (2026-12-30, local, not published)
**Fixed**
- The final decision is told which test command the controller already ran on that exact commit. Without it the CTO refused correct work twice, for a command that only the controller can run.

## 3.0.0rc4 (2026-12-30, local, not published)
**Fixed**
- A specification, plan or review whose session stops without answering is asked again after two minutes, once in the same session and then in a fresh one. It used to wait for a person. A session with a command of its own still running is left alone.
- A worker that stopped for good without handing in is told again, within its usual limit of restarts.
- Conversations are summarised about 15,000 tokens later: most of them now end before that.
- A test run shared between tasks can no longer see any task's contract.

## 3.0.0rc3 (2026-12-30, local, not published)
**Faster and cheaper**
- An integration runs the project's test command once for all the tasks it re-checks, instead of once per task already integrated.
- Plans that spread documentation over several tasks next to the code are sent back once; what documents a change goes with it or after it.
- Agents use the five-minute prompt cache: sessions never pause that long, and writing it costs less at list price.

**Fixed**
- A worker cannot end its turn without handing in: Claude Code's `Stop` hook reminds it once, with the exact command.
- A review, consultation or worker cut off by the death of the controller starts again at once, not after 20 minutes.
- An answer that ended in a connection error is noticed after a minute, not after 15.
- Git's background maintenance in a task no longer delays the collection of its work.
- `install.sh` in the package is executable, as the instructions say.
- The Overview shows each subscription window once.

## 3.0.0rc2 (2026-12-30, local, not published)
**Fixed**
- A worker whose long conversation was summarised by Claude Code could lose the exact hand-off command and leave finished work undelivered (also in 2.0).
  The delivery commands are now part of its system prompt.

## 3.0.0rc1 (2026-12-29, local, not published)
**New**
- `dte tui`: the Command Center. Animated crew tied to recorded events, seven screens, mouse, compact and ASCII layouts, the agents' real
  terminals through Herdr, and a simulation (`--demo`). A static Rust binary that only reads.
- Context use and subscription limits, when Claude Code or the API reports them.
- `dte adaptive`: a ladder of models, chosen per task by risk and by this project's record. Off by default.
- `dte memory`: lessons from refused and corrected work; recalled for later tasks if you turn it on.
- `dte twin` simulates the rest of the plan with one to six workers. `dte assurance` audits the record.
- `install.sh --prefix DIR`, to keep two versions side by side.

**Fixed**
- A transcript of absurd size no longer stops the controller's pass (present in 2.0).
- A failed upgrade leaves the installed version working; uninstalling removes only what the installer created.

**Unchanged**: without the new commands the engine behaves like 2.0; projects of 2.0 open as they are.

## 2.0.0rc1 (2026-12-29, local, not published)
Qualified for controlled local use: tests, integration and one complete real mission.

**New**
- The plan is checked before work starts: a command or target that does not exist, impossible TDD, a check that already passes.
- `dte blocked`: a worker says that a task cannot be done as written; the Principal Engineer plans again, at most twice, and finished work is kept.
- `dte task cancel`: the owner gives up a task without losing its work.
- Modes `solo`, `pair`, `elastic` (up to 6 workers) and `mission_critical`: automatic, or `dte run --mode`.
- Cost estimated at list price, with a ceiling, `api_max_usd`; the CTO's and engineer's sessions count too.
- Review in proportion to the risk; a `GO` needs evidence for every acceptance item.
- `StopFailure` hook: a worker stopped by a passing provider failure resumes by itself.

**Security**
- Three isolation flaws, **also present in 1.0.0rc1**: two ran commands outside the sandbox and one overwrote the user's files. Upgrade.

**Fixed**
- Requests in flight no longer pass the ceiling together.
- A narrow plan no longer hides the weakening of existing tests.
- `ACCEPTED` with a serious defect is refused. The evidence cache checks the policy and the integrity of its entry.
- A provider failure while the CTO or engineer is asked uses up no attempt and does not block the mission.
- A commit with a credential is refused; credentials are censored in check output and in records.

**Changed behaviour**
- In SOLO, and for changes to documentation only, the engineer does no separate review: the final decision reads the commit. The report says which.
- `dte run` without configuration admits up to 6 workers, if memory and CPU allow.

## 1.0.0rc1 (2026-12-29, local, not published)
First release candidate. Do not use it: see Security above.

- `dte research`, `dte remote` (experimental), `dte insights`, `dte login`, `dte doctor` and `install.sh`.
- A `NO_GO` becomes correction tasks, at most 2 rounds; `dte retry` allows one more.
- Fixed after a real mission and a real power cut: records that said DONE over empty files, a final decision that read the wrong files, and
  repository files that could be imported as DTE's own code.
