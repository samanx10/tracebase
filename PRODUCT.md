# Product

<!-- impeccable:product-schema 1 -->

> Written from `Tracebase + Conduit 7-Day Parallel Build Plan.md` without a live interview (the owner asked to proceed directly). Lines marked _(inferred)_ are assumptions to confirm.

## Platform

web

## Users

- **Primary:** engineers who build and ship LLM agents and need to know whether a change (prompt, model, tool) made the agent better or worse before it reaches users.
- **Secondary:** hiring managers and interviewers evaluating the author's engineering work through the public demo and repository _(inferred from the portfolio goal in the plan)_.

## Product Purpose

Tracebase runs agents durably, traces every step with cost, and blocks a new agent version unless regression evals pass. Success: a planted prompt regression is caught by the gate with the correct ordered reasons, and every run has a hierarchical trace with per-span cost.

## Positioning

The loop is closed in one tool: a trace becomes a saved case, a new version runs against the cases, and a gate produces a PASS/FAIL verdict with ordered reasons that decides promote or roll back. The public "What is real today" matrix (S/N/R/H levels per step) is a deliberate honesty differentiator.

Tracebase is an **agent harness** (durable loop, tool execution, step and budget limits, checkpoints) with an **eval harness** and release gate built in. Conduit is the governed tool gateway it calls. The backend stays Python: the model call dominates latency, and evals and structured outputs live in Python's ecosystem.

## Operating Context

- Demo agent: IT triage (searches runbooks, returns a structured `TriageResult`).
- Runtime: FastAPI on Cloud Run, Postgres (job queue with `FOR UPDATE SKIP LOCKED`, trace store), Vertex AI Gemini, MCP.
- Integrates with Conduit over MCP (`conduit.search_documents`); `trace_id` flows into Conduit's audit row.
- Sign-in: Google, GitHub, email + password (confirmed address required), or "Continue as demo". Demo users get a seeded workspace, a cap of 5 runs per session and a global daily spend cap.

## Capabilities and Constraints

- Steps F1–F11: create agent/version, durable run, model+tool calls, trace view, approval pause, save as case, new version, evals, gate, promote/rollback, metrics.
- 7-day build: many steps are stubbed at first. Level legend (S/N/R/H) definitions are **undecided** (current guess: Stub / Naive / Real / Hardened).
- Green and red are reserved for PASS/FAIL semantics.
- Separate product from Conduit; sibling identity (shared type family, radius and spacing; different accent and default theme).

## Brand Commitments

- Name: Tracebase. Dark neutral UI by default, monospace for ids and numbers, one accent that is not green or red.
- Copy rules: no generic CTA copy ("Get started"); primary CTA is "Run the demo".

## Evidence on Hand

- No measured numbers yet. Cost, latency, valid-output %, gate catch rate and A/A false-FAIL rate are measured Days 2–7. Never publish an unmeasured number.
- No customers, logos or testimonials exist; none may be implied.
- Screenshots of the real product land Day 3; until then, framed placeholders labelled as such.

## Product Principles

1. Honesty over polish: show the real level of every capability.
2. Every claim is backed by a trace, an eval or a measurement.
3. Block bad versions before they ship, with reasons a human can act on.
4. Cost is a first-class metric, not an afterthought.

## Accessibility & Inclusion

WCAG 2.2 AA contrast and keyboard access; respect `prefers-reduced-motion` _(inferred standard)_.
