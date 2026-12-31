# Adaptive engineering

Everything here is decided by rules you can read, recorded with its reason. What changes how work is done is
**off until you turn it on**; lessons are always written down, and used only if you ask. Whether the model
ladder or lesson recall improves results on real missions has not been measured: see [limitations](limitations.md).

## Model ladder
```sh
dte adaptive ladder haiku sonnet opus     # from the cheapest to the most capable; no names turns it off
```
| Situation | Starts on |
|---|---|
| Documentation only; low or medium risk | first rung |
| High risk, or paths such as `auth`, `crypto`, `migrations` | second rung |
| Critical mission, except documentation | top rung |
| At least 5 finished tasks here began on that rung and fewer than half passed at the first try | one rung higher |

Each refusal or requested change moves the task up one rung; it never moves down. A model outside your `api_model` policy is
never chosen. The ladder applies to developers; planning and review use the configured model. `dte adaptive` shows the record.

## Project memory
The controller writes down why work was refused, sent back, impossible or judged NO_GO. `dte memory list`, `dte memory search "..."`,
`dte memory forget <id>`. With `dte adaptive recall on`, a developer receives up to three lessons near its task, as data and never as
instructions, and only if they fit the context budget.

Recall is lexical (BM25 over words, parts of identifiers and shared paths). It is not an embedding search: "timeout" does not find
"deadline". In exchange nothing is downloaded and nothing leaves the machine.

## Plan simulation
`dte twin` runs the real scheduler forward over a copy of the ledger, with this project's own median times, for one to six workers. It
says when more workers stop helping and which chain of tasks holds the end back. Without finished tasks it counts steps, not time.

## Record audit
`dte assurance` re-reads the record: each acceptance item and its evidence, whether evidence and frozen criteria are unaltered, whether
the integrated commit is in the branch, whether gates and reviews back the decision. It exits 1 on a broken rule and does not run any check again.
On an old real mission it found three evidence files emptied by a power cut.
