# Status

What is real today, step by step. Honest levels, updated as things change. Resume and
landing-page claims only use steps at **R** or above.

**Levels** (working definitions until PRODUCT.md settles them):
**S** stub: the step works end to end but is deliberately simplified and labelled `STUB` in the code.
**N** naive: a real implementation with known gaps. **R** real: production-shaped, tested on its
failure paths. **H** hardened: measured, load- and failure-tested.

_Updated 2026-12-01 (end of Day 3)._

## Release loop (F1–F11)

| Step | What | Level | Where it stands |
| --- | --- | --- | --- |
| F1 | Create agent and immutable versions | N | Agents, versions with content hashes, live pointer (deferred FK). Sample agent loads idempotently with 3 seeded cases |
| F2 | Durable run | S | Runs execute in-process after the response (`BackgroundTasks`). Claimed once; not durable: a crash leaves it `running`. Day 4: Postgres job queue with leases |
| F3 | Model and tool calls | N | Provider-neutral `ModelClient`; offline `fake-triage` and Gemini on Vertex. Structured `TriageResult`, one output retry, `max_steps`, bad tool args sent back to the model, ungranted tools refused |
| F4 | Trace view | N | Every model and tool call is a span with tokens and cost; waterfall UI, 1 s polling while running. Day 5: contextvar spans, SSE |
| F5 | Approval pause | S | `risk` on every tool; policy auto-approves and records `approval: auto` on the span. Day 6: high-risk calls pause the run |
| F6 | Save as case | N | Any run becomes a case with a human-set expected category; once per run |
| F7 | New version | N | Edit prompt, model, tools, steps; identical content refused; numbered under a row lock |
| F8 | Evals | S | Every case on candidate and live, one scorer (`category_match`), one trial, baseline re-run each time, in-process |
| F9 | Gate | S | Passes when candidate mean ≥ live mean; ordered reasons stored. Catches the planted regression (removing a category from the prompt) in tests and in the browser |
| F10 | Promote and roll back | N | Promotion needs a passing eval against the *current* live version (stale evals refused); compare-and-set pointer flip; append-only history; rollback undoes the last promotion |
| F11 | Metrics | S | Per-version runs, success rate, p50/p95, tokens, cost (unknown stays unknown), computed on read over a window. Later: rollups |

## Platform

| Area | Level | Where it stands |
| --- | --- | --- |
| Auth (Google, GitHub, email + password, demo) | R | Better Auth, enumeration-safe, rate-limited, verified-email linking. Tested in the browser locally |
| API tests | N | 86 pytest tests against real Postgres (schema constraints, every failure path above, project isolation, demo caps) |
| Types and lint | N | ruff + pyright (`app/`, 0 errors). Test files aren't type-checked yet |
| App UI | N | shadcn/ui shell and pages (see `../APP-UI-GUIDE.md` in the workspace) |
| CI | N | GitHub Actions: API lint/types/tests on Postgres, web lint/types/tests/build, both images build. Not yet observed green on GitHub |
| Deploy | S | Scripts and images ready and smoke-tested locally (`docs/DEPLOYMENT.md`). **Not yet deployed:** needs a GCP project and billing |
| Budget alert | S | Created by `setup.sh`; not yet created (same reason) |

## Known gaps, worst first

1. Runs and evals aren't durable (F2): a restart mid-run strands them. The Day 3 "break it" test
   (kill the server mid-run) hasn't been run against the deployed service yet.
2. The gate is mean-vs-mean on one trial: one flaky case can pass or fail it. Day 6: trials and
   "no reliably passing case now reliably fails".
3. Test files aren't covered by pyright.
4. Real Gemini prices aren't in `prices.toml`; Gemini runs report cost as unknown.
