# Baseline Breaker

<p align="center">
  <b>A dark factory that measures its own score before it says yes.</b><br>
  Five coding-agent seats in Band Desktop, two model families, and one seat
  whose only job is to prove a revision beats the spec's own starting policy.
</p>

<p align="center">
  <a href="https://github.com/lcbasu/baseline-breaker/actions/workflows/ci.yml"><img alt="ci" src="https://github.com/lcbasu/baseline-breaker/actions/workflows/ci.yml/badge.svg"></a>
  <img alt="dependencies" src="https://img.shields.io/badge/runtime%20dependencies-0-brightgreen">
  <img alt="license" src="https://img.shields.io/badge/license-MIT%20%2F%20Apache--2.0-lightgrey">
</p>

---

Most software factories build what the spec says and stop when the checks go
green. That is enough when the job is "make it work". It is not enough when the
job also has a score: a simulator plays your service, counts what it loses, and
compares that with a plain starting policy written into the spec. A factory that
ships the starting policy scores exactly zero on that part, however clean its
code.

Baseline Breaker adds the seat those factories are missing. The **Measurer**
builds the starting policy the spec describes, as its own service, then plays the
supplied simulator against both versions on fresh seeds. It writes a verdict file
for the exact revision it measured, and the coordinator cannot accept a revision
without it. A revision that loses more than the reference, answers slowly, or
breaks a rule is blocked, with the numbers that say why.

The other four seats are the shape that won last time: one writer, independent
gates, and a reviewer from a different model family so that writer and reviewer
do not share a brain.

| Seat | Harness | Owns | Says no when |
|---|---|---|---|
| Coordinator | Claude Code | the plan, every handoff, stage boundaries | a gate has not passed for the exact revision |
| Implementer | Claude Code | every line of service code | never; it fixes what the gates find |
| Spec Auditor | Claude Code | a clause map of the spec, black-box probes, planted faults | a required clause has no passing probe |
| Reviewer | Codex | an independent reading and an independent check run | anything fails, reproduced from a clean build |
| Measurer | Codex | the reference policy, simulator runs, the verdict file | the revision loses, is slow, or breaks a rule |

The mandates in [`mandates/`](mandates/) are generic: they describe how the
factory works, never the problem it is solving. CI enforces that with the same
scan the event runs, plus a stricter word list of our own.

## What is in this repository

| Path | What it is |
|---|---|
| [`mandates/`](mandates/) | One mandate per seat; each starts with `Harness:`, `Model:`, `Effort:` |
| [`FACTORY.md`](FACTORY.md) | Seats, design choices and their cost, gates, how to stand it up |
| [`src/baseline_breaker/`](src/baseline_breaker/) | `bb`, the stdlib-only tool the seats run: `measure`, `gate`, `locked`, `mandates`, `isolation` |
| [`dispatch/`](dispatch/) | The single human message that starts a submitted run |
| [`scripts/`](scripts/) | Fresh seat homes, the isolated Band Desktop launch, the workspace seed |
| [`docs/run-plan.html`](docs/run-plan.html) | What is built, what needs a human, and the run schedule |
| `tests/` | Deterministic tests: fake simulators, fake Docker, no network |

## The Measurer, in one picture

```text
candidate revision ──┐                       ┌── <sha>-vs-reference.json
                     ├── same seed, same ────┤     allow | block
reference policy ────┘   profile, both run   └── checks: broken, latency,
                          on 2 vCPU / 3 GiB         sample size, improvement
```

`bb measure` plays each seed against both services in alternating order, so
neither side always runs on a warm machine. It derives seeds from the candidate
revision, so every revision meets quarters it has never seen, and nobody can
tune to a fixed seed. It then applies rules fixed before any run:

| Rule | Threshold | Why |
|---|---|---|
| Broken | any sample that raises | a broken answer zeroes the score |
| Latency | slowest request at most 0.5 s | half the 1 s limit, for a slower judge host |
| Sample size | at least 8 paired samples | fewer cannot separate signal from noise |
| Improvement | 95% lower bound of mean relative improvement above 0 | "probably better", not "better on one seed" |

Against the last accepted revision the improvement rule relaxes to
non-inferiority within 1%, so a correctness fix that costs nothing can pass.

## Use it

Python 3.12 and [uv](https://docs.astral.sh/uv/):

```sh
uv sync
uv run bb --help
uv run pytest
```

Measure a candidate against a reference, with a simulator adapter the Measurer
wrote for the job:

```sh
uv run bb measure \
  --adapter measure/adapter.py:play \
  --candidate-dir stage-2 --reference-dir measure/reference-stage-2 \
  --ready-path /health --revision "$(git rev-parse HEAD)" \
  --samples 12 --lock ../../heavy.lock --out measure/verdicts/stage-2
uv run bb gate measure/verdicts/stage-2/<first 12 of sha>-vs-reference.json --revision <sha>
```

## License

Dual-licensed under [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE), at your
option.
