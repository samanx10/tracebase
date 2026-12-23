# Leftovers and documented blockers (non-deployment)

Planned 2026-12-23; updated 2026-12-24 after the Tracebase merge (`phase-8/merge`) with what
shipped. The Conduit table is the plan's view: Conduit's own copy of this file records
what shipped there. Sources:
- Conduit: `STATUS.md` (Known gaps, row Gaps), `docs/AUDIT-PROGRESS.md`, and in-code `STUB` / `Day N` markers
- Tracebase: `STATUS.md` (Known gaps, row Gaps), `docs/AUDIT-PROGRESS.md` (TB-*), `handoff.md` Phase 5 TODOs, `docs/UI-OVERHAUL-PLAN.md`, `web/lib/site.ts` `TODO(user)`
- This audit's leftover-kind findings (`AUDIT-2.md`)

Hosting and deployment items are listed at the end only to show they were seen. They are out of scope.

Status values:
- **Phase 8 (W<N>)**: scheduled in `PHASE-8-PLAN.md`
- **Deferred**: not in Phase 8, with the reason
- **Done**: already finished; only the docs are stale
- **Shipped**: built and merged in Phase 8 (Tracebase rows updated at merge)

## Conduit

| # | Item | Source | Status | Notes |
| --- | --- | --- | --- | --- |
| C-L1 | hashing-v1 is lexical, and the evidence gate refuses 9/22 answerable questions | STATUS gap 1, C4 | **Phase 8 (W5)** | Local `embedder` (leaf-ir), calibrated per-space gate. Numbers re-measured, not claimed |
| C-L2 | Embeddings are a platform setting; no per-tenant model | STATUS gap 4, C2, ADR-007 | **Phase 8 (W5)** | `embedding_spaces`, re-embed jobs, BYOK OpenAI-compatible and Gemini spaces |
| C-L3 | Filtered HNSW starves small tenants (no iterative scan) | ADR-008, CBE-04 | **Phase 8 (W5, slice 3)** | Ships even if semantic embeddings slip |
| C-L4 | Approvals have no roles; creator can approve own agent's calls | STATUS gap 2, C9, CBE-09 | **Phase 8 (W1 + W3)** | Roles owner/admin/member; self-approval guard |
| C-L5 | At-most-once gap: approved then crashed means "approved, no result" forever | STATUS gap 2, C9, CPR-18 | **Phase 8 (W3)** | `executing` and `execution_unknown` states plus sweeper. Exactly-once execution stays out (tools aren't idempotent) |
| C-L6 | Any member can set the BYOK key | STATUS C4 | **Phase 8 (W1)** | admin+ only |
| C-L7 | `decided_by` is the user id, not a name | STATUS C9, CUX-10 | **Phase 8 (W3)** | |
| C-L8 | Web tokens carry no `groups` claim | STATUS gap 5, CPR-11 | **Phase 8 (W1)** | Better Auth teams as groups |
| C-L9 | No per-upload ACL field | STATUS C1 | **Phase 8 (W4)** | "Visible to" plus `PATCH /acl` |
| C-L10 | No UI or API reads the deletion trace | STATUS C1, CPR-19 | **Phase 8 (W4)** | |
| C-L11 | PDFs have no heading detection | STATUS C2, CPR-21 | **Phase 8 (W4, P3)** | Falls to Deferred if W4 runs out of time; the rest of W4 has priority |
| C-L12 | A summarised refusal's args and trace id aren't kept | STATUS C10, CD-014, CPR-20 | **Phase 8 (W3)** | Capped ring of 10 |
| C-L13 | Lazy expiry writes no audit row | STATUS C10, CBE-08 | **Phase 8 (W3)** | Background expirer |
| C-L14 | Ingest worker doesn't refuse to start as the owner | STATUS gap 8, CD-013 "Left", CBE-14 | **Phase 8 (W4)** | Plus reconnect and SIGTERM handling |
| C-L15 | No re-ingest route | CD-010 note, CBE-20 | **Phase 8 (W4)** | |
| C-L16 | Onboarding "Load demo corpus" stub (`STUB (Day 1)`) | `web/app/onboarding/page.tsx`, CUX-01 | **Phase 8 (W4)** | |
| C-L17 | Stale `Day 1` / `Day 5` comments; unused RefreshWhileActive and FilteredList | CUX-26 | **Phase 8 (W1/W3/W4)** | |
| C-L18 | Quality report near-duplicates are exact-after-normalisation, not fuzzy | STATUS C3 | **Deferred** | Low user impact. Content-hash dedupe (W4) covers the common case |
| C-L19 | Injection suite uses a scripted agent, not a model | STATUS gap 3 | **Deferred** | Needs live model calls (out of scope). The scripted worst case stays the gateway's proof |
| C-L20 | Revoke committing while a tool is already running can't stop that run | CD-005 "Left by design" | **Deferred (by design)** | Bounded by `executeTimeout` 30 s; documented |
| C-L21 | Per-IP auth limits need one proxy that sets X-Forwarded-For | STATUS Human auth, WEB-3 | **Deferred (deployment)** | Proxy topology is a hosting concern |
| C-L22 | Compose redis comment "Not used until the MCP pipeline lands" is stale | XDX-19 | **Phase 8 (W5 owns compose)** | |
| C-L23 | README `uv run python -m ingest.seed acme` errors (needs `--tenant`); "either side links to the other" claim | XDX-19 | **Phase 8 (lead, from W9 notes)** | The claim becomes true with W3/W9 |
| C-L24 | Custom tools: upstream MCP server proxy | CPR-02, CBE-06 | **Deferred** | Phase 8 ships the `http` tool type only (W2 P3). The proxy needs session handling and tools/list import UX, which is too big to do alongside |
| C-L25 | Per-agent and per-grant rate limits | CPR-25 | **Deferred** | Global limits are adequate at current scale; schema change touches the hot path |
| C-L26 | Audit monthly partitioning | CBE-18 | **Deferred** | Indexes plus retention prune are enough for now; partitioning an append-only, trigger-guarded table needs its own design |
| C-L27 | Shared UI kit with Tracebase | XDX-25, STATUS ("`../kit` no longer synced") | **Deferred** | High churn across both apps. Phase 8 adds an auth-file drift check (W8) instead |
| C-L28 | Drop `chunks.embedding` column | EMBEDDINGS-RESEARCH 4.12 step 6 | **Phase 8 (W5, conditional)** | Only after parity and soak; otherwise deferred |
| C-L29 | A real provider call from this repo (answers) has never run | STATUS C4 | **Deferred** | Live paid calls are out of scope; httptest coverage only |

## Tracebase

| # | Item | Source | Status | Notes |
| --- | --- | --- | --- | --- |
| T-L1 | Provider retries; interrupted-trial recovery after provider failures | AUDIT-PROGRESS TB-005, TB-018, TB-009 (partial), TPR-09, TBE-09 | **Shipped (W7)** | Provider 429/5xx/timeouts re-enqueue with backoff and Retry-After; eval resume keeps scored trials |
| T-L2 | Replay policy is exact matching | TB-007, TPR-11 | **Shipped (W7)** | Matching by tool and arguments anywhere; low-risk local tools fall back to live and the gate reports it as a change |
| T-L3 | No whole-job deadline for tools or infrastructure stalls | TB-016 (partial), TPR-12 | **Shipped (W7)** | Run, eval and tool deadlines. Deadlines restart on each claim; a timed-out sync tool thread finishes in the background |
| T-L4 | Low-risk tools are at-least-once on resume | STATUS gap 4, TPR-22 | **Shipped (W7 + W9)** | `ToolContext.idempotency_key` and `_meta.idempotency_key`. Exactly-once is not promised |
| T-L5 | Zero gate tolerance is uncalibrated for live models | TB-026, STATUS F9, TPR-14 | **Shipped (W6) partly** | Per-agent release policy (trials 1/3/5, tolerance 0 to 0.5). Real calibration needs live model runs: **Deferred** |
| T-L6 | Provider refusal classification remains open | TB-024 (partial) | **Deferred** | Needs real provider responses to classify; no live calls in scope |
| T-L7 | Lost returned usage can't be reconstructed after a failed write plus process loss | TB-027 (partial) | **Deferred (accepted)** | Conservative reservation already bounds cost; documented |
| T-L8 | Historical spans without reservation metadata can't be reconstructed | TB-019 | **Deferred (accepted)** | Historical data only; fixed for new calls. AUDIT-PROGRESS "next priorities" line updated by the lead |
| T-L9 | Cancelling a run leaves the Conduit hold pending | STATUS Conduit row, TPR-08, XDX-05 | **Shipped (W9, Tracebase side)** | Cancel calls `withdraw_call`; `withdraw_state` retried by the poller. Needs Conduit W3 merged |
| T-L10 | Conduit tool specs aren't part of the version hash | STATUS Conduit row, TPR-07 | **Shipped (W9)** | Spec hash in content_hash (old formula in equivalent_hashes) and in the eval cache key |
| T-L11 | handoff.md Phase 5 TODOs unchecked though built; stale head commit and migration numbers | handoff.md, TPR-23 | **Done (code); STATUS and AUDIT-PROGRESS updated at merge** | handoff.md was not rewritten in this merge run (the lead run may not commit it); rewrite it next |
| T-L12 | Phase 5 TODO: both STATUS files and handoffs updated | handoff.md | **Partly done** | Tracebase STATUS updated row by row at merge; handoff.md pending |
| T-L13 | Phase 5 TODO: record the 3-minute demo video | handoff.md | **Deferred** | Needs the finished Phase 8 UI and a human-paced recording session; schedule after the walkthrough in the definition of done |
| T-L14 | Phase 5 TODO: browser pass on the new UI | handoff.md | **Not done** | No browser walkthrough of the merged UI in the merge run; the clean-machine walkthrough in the definition of done is still owed |
| T-L15 | UI overhaul plan phases 1-3 (page bar, split-pane run page, command palette) | docs/UI-OVERHAUL-PLAN.md, TUX-21 | **Shipped (W8 + W6)** | Page bar, split-pane run page, command palette |
| T-L16 | `TODO(user)` in `site.ts` (repo name, subdomain, mailbox) | site.ts:3,11,22, TPR-24 | **Shipped (W8)** for the env overrides; **Deferred (user decision)** for the values | `SITE_GITHUB_URL`, `SITE_CONTACT`; `deploy/gcp/deploy.sh` passes them when `config.sh` sets them |
| T-L17 | Metrics file marked STUB; eval spend missing | metrics.py:3, TPR-15 | **Shipped (W6)** | Known cost plus unpriced count, eval spend, daily series |
| T-L18 | README claims Conduit integration is "planned", and documents a `tracebase gate --explain` CLI that doesn't exist | XDX-19 | **Shipped (lead)** | README reworded; the CLI stays **Deferred** (CI-GATE.md with API tokens covers it) |
| T-L19 | DEVELOPMENT.md rate limits (120/min) and container names stale | XDX-19 | **Shipped (lead)** |  |
| T-L20 | STATUS header "branch phase-5, uncommitted" | XDX-19 | **Shipped (lead)** |  |
| T-L21 | Scheduled evals and drift checks | TPR-20 | **Deferred** | Depends on W7 resilience and webhooks landing first; next phase |
| T-L22 | Hard-delete agents (cascade) | TBE-11 | **Deferred** | Archive ships (W6); hard delete needs a retention and legal stance |
| T-L23 | Email notifications for approvals | TPR-19 | **Deferred** | Webhooks ship (W7). Email needs approver lists from the web DB |
| T-L24 | LLM-judge scoring for free-form outputs | TPR-02 phase 3 | **Deferred** | Needs model calls in evals and a calibration story; JSON-path checks ship |
| T-L25 | Real provider first-answer validity and pricing checks | STATUS gap 5 | **Deferred** | Live paid calls out of scope |
| T-L26 | Local `reset_password` is a simulation | STATUS gap 1 | **Deferred (by design)** | It's the demo tool; real side-effect tools come through Conduit |

### New in Phase 8 (Tracebase)

| # | Item | Source | Status | Notes |
| --- | --- | --- | --- | --- |
| T-L27 | Arbitrary version diff `?a=&b=` | W6 item 14, TPR-16 | **Deferred** | P3; the comparison shows candidate against live |
| T-L28 | Per-project runtime settings have no UI | W7 extra | **Deferred** | `GET/PUT /settings/runtime` (eval concurrency, queue cap, run retention) is API-only |
| T-L29 | Rerun takes no `Idempotency-Key` | W7 known gap | **Deferred** | The button disables while pending |
| T-L30 | Member changes are not in `settings_events` | W8 known gap | **Deferred** | They happen in Better Auth on the web side; a removed member keeps API access up to 15 min |
| T-L31 | `web/lib/email.ts` still reads `EMAIL_LOG_LINKS`, not Conduit's `EMAIL_LOG_ONLY` | W8 known gap | **Deferred** | Needs the compose line renamed in the same change; `tracked` in the shared-auth lock |
| T-L32 | Palette eval list reads `/agents/{id}/evals` for up to 5 agents | W8 known gap | **Deferred** | A cross-agent `GET /evals?limit=` would replace it |
| T-L33 | Fair-claim cap is soft; SSE stream cap is per process | W7 known gaps | **Deferred (accepted)** | |
| T-L34 | Holds polled with the agent's current Conduit identity; disconnect gets one withdraw attempt | W9 known gaps | **Deferred** | Identity changes are refused while holds are pending (409), so no hold is stranded; storing the connection scope on the approval would allow the change instead |
| T-L35 | Conduit contract fixtures came from a scratch merge of Conduit W2+W3+W9 | W9 risk 1 | **Open** | After Conduit's merge, regenerate there and run `scripts/sync-conduit-contracts.sh` here if the wire format changed |
| T-L36 | `list_runs` keeps runs of archived agents in the unfiltered list | W6 note | **Deferred** | Optional; the agent page still lists them |
| T-L37 | Shared sign-in files differ from Conduit's Phase 8 merge | final check, XDX-17 | **Shipped** | Ported Conduit W4: `/auth/verified`, `/signup`, `/login` and `LoginForm` send a signed-in user to the destination and `/app` routes someone without a project to onboarding (which lists their invitations); the organization HTTP endpoints are closed (`ORGANIZATION_PATHS` in `lib/auth.ts`); onboarding actions refuse demo sessions. Conduit's own organization setup in `lib/auth.ts`, `lib/session.ts` and onboarding is explained in the lock notes. Lock recorded at Conduit `8209972`, so the check passes against Conduit `phase-8/merge` and against `main` once Conduit fast-forwards it |
| T-L38 | Not exercised before merge | final QA | **Open** | Real email, Slack and webhook delivery (email was log-only), container images and `compose --profile full` (image builds fail over SSH), and a GitHub CI run. A browser pass over the final UI fixes (Conduit test error, import dialog) was not repeated |
| T-L39 | An API token with the `admin` scope can save a Conduit connection that keeps the stored secret | final review | **Deferred (accepted)** | Only for the same client ID and gateway URL, so the secret can't leave for another host |

## Cross-product

| # | Item | Source | Status | Notes |
| --- | --- | --- | --- | --- |
| X-L1 | `deploy/joint/up.sh seed` can't reach the DB | XDX-02 | **Shipped (W9)** | Passes DATABASE_URL, validates tenant and tools; `docs` and `token` subcommands |
| X-L2 | Joint flow has no CI; the live test needs an undocumented admin token | XDX-18 | **Shipped (W9)**; not yet run on GitHub | `mint-dev-token`, `.github/workflows/joint.yml`, golden fixtures. The live test passed locally against a scratch merge of Conduit W2+W3+W9 |
| X-L3 | One Conduit agent per Tracebase workspace | XDX-15 | **Shipped (W9)** | Holds are polled with the agent's current identity, so changing it (client ID, gateway, or an agent's first own identity) is refused with 409 while holds made through it are pending |
| X-L4 | Glossary and vocabulary drift | XDX-24 | **Shipped (W9)** | `docs/GLOSSARY.md` |
| X-L5 | Tracebase never got Conduit's Phase 6 auth hardening | XDX-17 | **Shipped (W8 slice A)** | Highest-priority security item in Tracebase |

## Seen but out of scope (hosting and deployment)

These are recorded so nothing is lost. None are in Phase 8.
- Conduit: production hosting (STATUS gap 6), GCP scripts never run and don't pass signing/secrets keys; S3 static keys only, no instance roles or workload identity, uploads buffered in memory to sign (gap 7); runtime logins use passwords, no Cloud SQL IAM (gap 8); compose `full` and GCP scripts not yet run with the role split; Cloud Run job trigger reserved, not built (C1).
- Tracebase: Conduit integration hosted (gap 1); Cloud Run streaming and shutdown validation (gap 2, TB-002/010); durability on the deployed service and scale-to-zero queue wake-up (gap 3); compose and GCP details (gap 6).
