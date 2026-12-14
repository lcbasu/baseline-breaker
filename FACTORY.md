# FACTORY

Baseline Breaker is a five-seat, two-family software factory for Band Desktop. One seat
writes code. Three seats can each block a revision, for different reasons, and two of
them run on a different model family from the writer. The fifth seat coordinates.

The factory is generic. Nothing in `mandates/` names the problem it is solving; the job
arrives in one dispatch message. Point the same mandates at another specification and
they still make sense.

## Seats

| Seat | Harness | Model | Effort | Owns | Blocks when |
|---|---|---|---|---|---|
| Coordinator | Claude Code | claude-sonnet-5-5 | high | plan, handoffs, stage boundaries, final report | a gate has not passed for the exact revision |
| Implementer | Claude Code | claude-opus-5-5 | high | every line in the stage folders | never; fixes what the gates find |
| Spec Auditor | Claude Code | claude-opus-5-5 | high | clause map, black-box probes, planted faults (`audit/`) | a required clause has no passing probe, or a planted fault goes uncaught |
| Reviewer | Codex | gpt-6-luna | xhigh | independent reading and check run from a clean build | any check fails, or code is shaped to the visible checks |
| Measurer | Codex | gpt-6-luna | xhigh | reference build of the starting policy, simulator adapter, verdict files (`measure/`) | the revision loses to the reference, answers slowly, or breaks a rule |

## Why this shape

| Choice | Reason | Cost |
|---|---|---|
| One writer | Every line of product code traces to one seat; reviews cannot be self-reviews | The writer is the critical path; the other seats work in parallel around it |
| Reviewer and Measurer on Codex | A reviewer on the writer's model family tends to share its blind spots | A second subscription; Codex usage limits become a second clock |
| A Measurer seat | When a job has a score, "the checks pass" is not "the work is good". The reference build makes the zero mark measurable inside the room | One more seat's tokens, and simulated runs take machine time |
| Thresholds fixed in code, not in prompts | A seat cannot talk a gate down; the rule that blocked a revision is the rule that was written before the run | Occasionally blocks a harmless change; the non-inferiority fallback covers that |
| Seeds derived from the revision | Every revision meets runs it has never seen, so nobody can tune to a seed | Two measurements of different revisions are not on the same seeds; each verdict compares paired plays only |
| Fresh container per play, 2 vCPU / 3 GiB | Matches the judged isolated run; no play inherits state from another | A few seconds of start-up per play |
| One lock for every heavy run | Overlapping builds and simulations fail on timing alone | Heavy runs queue; seats read and review while they wait |
| Spec Auditor with planted faults | A probe that never fails proves nothing. Planting a fault and watching a probe catch it does | Time per stage; faults live only in scratch copies |

## The Measurer's gates

`bb measure` plays the same seeds against the candidate and the reference, alternating
which goes first, and writes `measure/verdicts/stage-<n>/<revision>-vs-<reference>.json`.

| Check | Passes when |
|---|---|
| reference_valid | the reference completed every play (otherwise nothing can be certified) |
| candidate_not_broken | the candidate completed every play without breaking a rule |
| latency | the slowest request of every play is at most 0.5 s (half the 1 s limit) |
| sample_size | at least 8 paired plays completed |
| improvement | the 95% bootstrap lower bound of the mean relative improvement is above 0 against the reference, or at least -1% against the last accepted revision |

`bb gate <verdicts> --revision <id>` exits 0 only if every verdict allows exactly that
revision. The Coordinator runs it and pastes the output before declaring a stage final.

If improvement alone has blocked three revisions in a row, the Coordinator accepts the
best revision that is non-inferior to the reference and passes every other gate, and
says so in the report. Correctness gates never relax.

## Stand it up

1. Install Band Desktop, Claude Code, Codex CLI, Docker and Python 3.12; sign in to Band.
2. `scripts/seat-homes.sh <run>`, then sign each new home in with your subscription.
3. `scripts/seed-run.sh <run>` lays out the workspace in `/Users/Shared/bb-<run>`;
   `scripts/kit-venv.sh <run>` installs the event harness.
4. `uv run bb isolation --claude-home ~/.claude-bb-<run> --codex-home ~/.codex-bb-<run> --workspace /Users/Shared/bb-<run>`
   must print `ok`.
5. `scripts/band-isolated.sh <run>` starts Band with the run homes.
6. In Band, create five agents named as in the table, each with **This Device**, the model
   and effort above, working directory `/Users/Shared/bb-<run>/band-work/result`, and the
   instructions file `mandates/<seat>.md`. Claude Code seats: Claude customizations **Use
   my Claude setup** (which now means the run home). Codex seats: tool access **Full
   access**, so they can run Docker. On each agent turn on **Override Band skills** with
   none ticked and **Exclude inherited MCP servers**.
7. Create one room, add all five seats, paste `dispatch/dispatch.txt` with the workspace
   filled in, and send nothing else.
8. After the run: `uv run bb isolation ... --after-run` must print `ok`; download the room
   as `room.json`; run `python -m harness usage` for `usage.json`; run `harness check`.

## Catching and recovering from bad work

| Failure | Caught by | Recovery |
|---|---|---|
| A requirement the shipped checks never test | Spec Auditor's clause map and probes | REJECT with clause, probe command, expected and actual |
| Code shaped to the visible checks | Reviewer, reading against the spec | REJECT; the Implementer rebuilds from the spec |
| A revision that loses more than the starting policy | Measurer's improvement check | REJECT with per-play numbers; the Measurer points at where the loss comes from |
| A slow answer | Measurer's latency check on judge-sized containers | REJECT naming the play and the seconds |
| A stale approval of an older revision | `bb gate` compares full revision ids | The Coordinator cannot declare the stage final |
| Overlapping heavy runs | The shared lock | Runs queue instead of failing on timing |
| A seat inheriting the operator's setup | `bb isolation`, before and after the run | Start a fresh run with fresh homes |

## Measured on the submitted run

Filled in from the room log, `usage.json` and the verdict files after the submitted run:
wall-clock time per stage, tokens and spend per model, rejections per seat and what each
changed, faults planted and caught, and the measured improvement over the reference per
stage with its lower bound.
