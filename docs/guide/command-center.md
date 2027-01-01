# Command Center

`dte tui` opens it for the project in the current directory, which may be empty.
`dte tui --demo` plays a simulated mission and needs no project. Everything it does is a `dte` command you could type; the controller decides.
Closing it changes nothing for the team, which goes on working.

## Screens
| Key | Screen | Shows |
|---|---|---|
| `1` | Overview | CTO and Principal Engineer, zero to six developers, DEVOPS, QA, SECURITY, RELEASE; mission, gates, latest events |
| `2` | Agents | model, context, tokens, estimated cost, memory and CPU of each agent; details of the selected one |
| `3` | Tasks | state, delivery, review, gates, attempts, what each task waits for |
| `4` | Usage | your caps, the provider's limits, tokens and estimated cost by model |
| `5` | Research | claims with their verification state, earlier missions, lessons recorded |
| `6` | Metrics | first-pass rate, times, rework, host and process resources |
| `7` | Logs | the event log |
| `8` | Team | provider, model and substitutes of each role; what is known of each provider's cost; presets; `enter` changes it |
| `9` | Setup | what this project still needs, in order, and the spending limit (Claude only); `enter` does it. It shows the folder before you trust it. Your projects are here too |

## Giving work
`n` opens the editor for a mission, or for your answer when the CTO asks. Paste as much as you like: nothing is cut, and a text over the limit is refused
with its size. `Ctrl+R` switches between building and research, `Ctrl+S` sends, `Esc` closes and keeps the draft until you leave the Command Center.
`x` lists what can be done now: start, stop, retry, answer, set the spending limit. Anything that removes a protection explains itself and waits for `y`.

Other keys: arrows or `j`/`k` select, `enter` opens details, `a` opens the agent's **real terminal** in Herdr (detach with
Herdr's own key and you are back), `m` motion, `g` ASCII, `?` help, `r` reads again, `q` quits. The mouse works on tabs, agents and tasks.
Under 100 columns or 32 rows the overview becomes a list. Options: `--ascii`, `--no-motion`, `--no-mouse`; `NO_COLOR` is honoured.
ASCII is chosen automatically when the locale is not UTF-8.

## What the animation means
Each robot's face and desk follow the ledger, the process table and the review state; nothing moves for decoration alone.
The letter that crosses the stage is the latest recorded handoff. With the controller stopped, everyone is off.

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
