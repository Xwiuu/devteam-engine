# Command Center

`dte tui` opens it for the project in the current directory, which may be empty.
`dte tui --demo` plays a simulated mission and needs no project. Everything it does is a `dte` command you could type; the controller decides.
Closing it changes nothing for the team, which goes on working.

## The first time
It looks at the folder and, if something is missing, asks for it, one question at a time: programs, repository, first commit, trust, tests, sign-in, team, spending limit.
`Esc` leaves a question for later; the button Finish the setup, or `Ctrl+S` in the text, comes back to it. Trusting the folder and committing your files show what they do and wait for `y`.
A project of an earlier version keeps its settings: you are told what is new and go on.

For the team you choose a preset and can change any role later:

| Preset | Who works |
|---|---|
| Economy | Sonnet decides, Haiku writes |
| Balanced | Opus decides, Sonnet plans and writes |
| Maximum quality | Opus in every role; costs the most |
| Custom | the Team screen, role by role |

Presets use Claude only, the one provider whose cost DTE can measure and stop. Model names come from the documentation: the first session tells whether your plan has each one.

## Screens
| Key | Screen | Shows |
|---|---|---|
| `1` | Overview | CTO and Principal Engineer, zero to six developers, DEVOPS, QA, SECURITY, RELEASE; the mission, or a place to write one; gates, latest events |
| `2` | Agents | model, context, tokens, estimated cost, memory and CPU of each agent; details of the selected one |
| `3` | Tasks | state, delivery, review, gates, attempts, what each task waits for |
| `4` | Usage | your caps, the provider's limits, tokens and estimated cost by model |
| `5` | Research | claims with their verification state, earlier missions, lessons recorded |
| `6` | Metrics | first-pass rate, times, rework, host and process resources |
| `7` | Logs | the event log |
| `8` | Team | provider, model and substitutes of each role; what is known of each provider's cost; presets; `enter` changes it |
| `9` | Setup | what this project still needs, in order, and the spending limit (Claude only); `enter` does it. It shows the folder before you trust it. Your projects are here too |

## Giving work
Without a mission, the centre of the Overview asks what to build: write there, or paste as much as you like. Nothing is cut, and a text over the limit is refused
with its size. `Ctrl+R` switches between building and research. `Ctrl+S` shows what is about to start: the team, the limit and the risks you accept. Nothing is sent before you say so there,
and the team starts by itself. The draft is kept until you send it or leave the Command Center.
An interrupted mission, a question of the CTO or a blocked mission takes the same place, with the buttons that go on from there; `n` opens the text from any screen.

`Ctrl+P` searches every command that can be given now; `x`, or the right button of the mouse, lists those of the selected item. When something fails, the window says why and has the buttons to solve it.
Anything that removes a protection explains itself and waits for `y`.

Other keys: `Tab` goes through the buttons, arrows or `j`/`k` select, `enter` opens details, `a` opens the agent's **real terminal** in Herdr (detach with
Herdr's own key and you are back), `m` motion, `g` ASCII, `?` or `F1` help for the screen you are on, `r` reads again, `q` quits (`Ctrl+C` while writing). The mouse works on everything you can choose.
Under 100 columns or 32 rows the overview becomes a list. Options: `--ascii`, `--no-motion`, `--no-mouse`; `NO_COLOR` is honoured.
ASCII is chosen automatically when the locale is not UTF-8.

## What the animation means
Each robot's face and desk follow the ledger, the process table and the review state; nothing moves for decoration alone.
The letter that crosses the stage is the latest recorded handoff. A team that has not begun is idle; one that was stopped in a mission is off duty, and its work is kept.

## Where each figure comes from
| Figure | Source | When it is missing |
|---|---|---|
| Progress | tasks integrated / tasks planned, from the ledger | no plan yet |
| Tokens | the usage the API returned, in the session's transcript; project totals from the broker | session has no answer yet |
| Cost | tokens at the public list price; **not** what a subscription is charged | unknown models use the dearest price |
| Context | tokens of the last prompt; the percentage is the one Claude Code gives its [status line](https://code.claude.com/docs/en/statusline) | reviews and planning run without a status line: tokens only |
| Limits | `anthropic-ratelimit-*` response headers seen by the broker, or the status line's `rate_limits` | the provider did not report them |
| Memory, CPU | `/proc` (PSS), by the mark the controller puts on each process | process gone, or not yours |

`-` always means "not measured". There is no percentage of completion inside a task, because nothing measures it.
