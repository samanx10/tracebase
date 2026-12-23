# Glossary

The words Tracebase and Conduit share, so the two products (and their docs) mean
the same thing by them. Conduit keeps the same list in its `docs/GLOSSARY.md`.

**Workspace.** One team's space: its members, agents, runs, evals and settings
(Tracebase's API calls it a project, `project_id`). A Tracebase workspace connects
to one Conduit workspace (a Conduit tenant); one Tracebase agent may use its own
Conduit agent in it.

**Agent.** In Tracebase, what you build, evaluate and release: versions of a prompt,
model and tools. When it calls Conduit it does so as a Conduit agent, a machine
identity with client credentials and grants.

**Held.** A tool call paused until a person decides. Tracebase's own risky tools
are held for review in Tracebase ("Waiting for review"). A Conduit tool call that
Conduit holds (`PENDING_APPROVAL`) is decided in Conduit only and shown here as
"Held in Conduit"; the run waits.

**Approved.** A person allowed the held call. For a Conduit call, Conduit runs it
once and Tracebase picks up its stored result; the run resumes.

**Rejected.** A person refused a held Conduit call; it never ran. Tracebase's own
reviewers *deny* local tool calls; a decision made in Conduit is always recorded as
rejected.

**Expired.** Nobody decided in time; the call never ran. The run continues and the
model is told the call was rejected.

**Withdrawn.** Tracebase took a held Conduit call back (`withdraw_call`) before
anyone decided, because its run was cancelled. It never runs. The run page shows
whether Conduit confirmed it ("Withdrawn in Conduit") or not yet.

**Disconnected.** Conduit was disconnected in Tracebase while a call was held; the
hold was closed in Tracebase without a decision from Conduit.

**Trace.** One run's calls. Tracebase sends the run id as `_meta.trace_id` and the
run page as `_meta.trace_url` with every Conduit call, so Conduit's audit log and
approval queue link back to the run.

**Connection string.** `conduit-connect:v1:` and base64url JSON with Conduit's
gateway URL, web URL, client ID and secret. Conduit shows it once for a new agent;
paste it in Settings → Conduit.
